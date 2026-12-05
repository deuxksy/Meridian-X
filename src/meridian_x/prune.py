"""멈춘 Transmission 토렌트 정리 (meridian prune).

시더 0 이거나 관찰 기간 동안 진행이 없는 미완료 토렌트를 찾아, --apply 일 때만 삭제하고
이력에는 pruned 표시를 남겨 다시 수집되게 한다.
"""
import logging
from datetime import datetime, timedelta, timezone

from .core import load_config
from .db import MeridianDB
from .transmission import TransmissionClient

logger = logging.getLogger(__name__)

DEFAULT_DAYS = 1.0
DEFAULT_MIN_PROGRESS = 1.0
ZERO_SEEDER_GRACE_SECONDS = 600


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _collect_rows(client, now: datetime) -> list[dict]:
    """미완료 토렌트를 판정에 쓰는 dict로 변환. 응답한 트래커가 없으면 시더 수는 알 수 없음(None)이다."""
    now_epoch = now.timestamp()
    rows = []
    for torrent in client.list_torrents():
        fields = torrent.fields
        if fields.get("isFinished"):
            continue
        valid = [
            s.seeder_count for s in (torrent.tracker_stats or [])
            if getattr(s, "last_announce_succeeded", True) and s.seeder_count is not None and s.seeder_count >= 0
        ]
        started = bool(fields.get("startDate"))
        rows.append({
            "infohash": torrent.info_hash,
            "torrent_id": torrent.id,
            "name": torrent.name,
            "size": int(fields.get("sizeWhenDone") or 0),
            "downloaded_ever": int(fields.get("downloadedEver") or 0),
            "started": started,
            "seeders_max": max(valid) if valid else None,
            "peers_sending": int(fields.get("peersSendingToUs") or 0),
            "active_seconds": int(fields.get("secondsDownloading") or 0) if started
            else int(max(0, now_epoch - (fields.get("addedDate") or now_epoch))),
            "peers_connected": int(fields.get("peersConnected") or 0),
            "downloading": fields.get("status") == 4,
        })
    return rows


def classify_torrents(
    torrents: list[dict],
    snapshots: dict[str, tuple[int, int, str]],
    now: datetime,
    days: float = DEFAULT_DAYS,
    min_progress: float = DEFAULT_MIN_PROGRESS,
    grace_seconds: int = ZERO_SEEDER_GRACE_SECONDS,
) -> dict:
    """미완료 토렌트를 삭제 후보와 스냅샷 갱신 대상으로 분류한다 (순수 함수)."""
    candidates: list[dict] = []
    upserts: dict[str, tuple[int, int, str]] = {}
    observing = new_baseline = waiting = 0
    window = timedelta(days=days)

    for t in torrents:
        # 연결된 피어가 있으면 순간적으로 송신이 0일 수 있어 즉시 판정하지 않는다.
        if (t["seeders_max"] == 0 and t["peers_sending"] == 0 and t["peers_connected"] == 0
                and t["active_seconds"] >= grace_seconds):
            candidates.append({**t, "reason": "시더 0"})
            continue
        # 정지했거나 대기 중인 토렌트는 받지 않는 것이 정상이므로 무진행 판정에서 뺀다.
        if not (t["started"] and t["downloading"]):
            waiting += 1
            continue

        seen_at = now.isoformat()
        current = (t["size"], t["downloaded_ever"], seen_at)
        snap = snapshots.get(t["infohash"])
        if snap is None:
            upserts[t["infohash"]] = current
            new_baseline += 1
            continue

        snap_size, downloaded, snap_at = snap
        if snap_size != t["size"]:
            # 크기가 바뀌면(메타데이터 도착 등) 비교 기준이 다르므로 기준점을 다시 잡는다.
            upserts[t["infohash"]] = current
            new_baseline += 1
            continue
        size = t["size"]
        delta = t["downloaded_ever"] - downloaded
        # 받은 양이 줄었다면 토렌트가 다시 추가된 것이므로 기준점을 다시 잡는다.
        progressed = delta < 0 or (size > 0 and delta * 100.0 >= size * min_progress)
        if progressed:
            upserts[t["infohash"]] = current
        elif now - datetime.fromisoformat(snap_at) >= window:
            candidates.append({
                **t,
                "reason": "무진행",
                "progress_pct": delta * 100.0 / size if size else 0.0,
                "snapshot_at": snap_at,
            })
        else:
            observing += 1

    return {
        "candidates": candidates,
        "upserts": upserts,
        "observing": observing,
        "new_baseline": new_baseline,
        "waiting": waiting,
    }


def run_prune(
    days: float = DEFAULT_DAYS,
    min_progress: float = DEFAULT_MIN_PROGRESS,
    apply: bool = False,
    keep_data: bool = False,
) -> dict:
    tx_config = load_config().get("transmission", {})
    client = TransmissionClient(
        rpc_url=tx_config["rpc_url"],
        user=tx_config.get("rpc_user"),
        password=tx_config.get("rpc_password"),
        timeout=tx_config.get("timeout", 30),
    )
    db = MeridianDB()

    now = _now()
    rows = _collect_rows(client, now)
    snapshots = db.get_torrent_snapshots()
    result = classify_torrents(rows, snapshots, now, days, min_progress)
    # 끝내거나 이미 사라진 토렌트의 기준점은 더 비교할 대상이 없어 지운다.
    stale = [h for h in snapshots if h not in {r["infohash"] for r in rows}]
    if stale:
        db.delete_torrent_snapshots(stale)
    candidates = result["candidates"]
    started = sum(1 for r in rows if r["started"])

    logger.info(f"=== Prune: started {started} / waiting {result['waiting']} (unfinished) ===")
    logger.info(f"Candidates: {len(candidates)} (시더 0 또는 {days:g}일간 진행 {min_progress:g}% 미만)")
    for idx, c in enumerate(candidates, 1):
        percent = c["downloaded_ever"] * 100.0 / c["size"] if c["size"] else 0.0
        extra = f"  증가 {c['progress_pct']:.2f}%  스냅샷 {c['snapshot_at'][:16]}" if c["reason"] == "무진행" else ""
        logger.info(f"  {idx:2d}. [{c['reason']}] {c['name']}  {percent:.2f}%{extra}")
    logger.info(f"Observing (기간 미만): {result['observing']}  New baseline: {result['new_baseline']}")

    db.upsert_torrent_snapshots([(h, *values) for h, values in result["upserts"].items()])

    removed = failed = marked = 0
    if apply:
        for c in candidates:
            try:
                client.remove_torrent(c["torrent_id"], delete_data=not keep_data)
            except Exception as e:
                # 응답 지연·timeout으로 실패해도 daemon이 이미 지웠을 수 있어 실제 존재 여부로 판정한다.
                if any(t.info_hash == c["infohash"] for t in client.list_torrents()):
                    failed += 1
                    logger.error(f"  [Failed] {c['name']}: {type(e).__name__}")
                    continue
                logger.warning(f"  [Removed] {c['name']} (응답 지연: {type(e).__name__})")
            removed += 1
            marked += db.mark_pruned_by_infohash(c["infohash"])
            db.delete_torrent_snapshots([c["infohash"]])
            logger.info(f"  [Removed] {c['name']}")
    else:
        logger.info("(dry-run) --apply 로 삭제합니다.")

    unlinked = removed - marked
    logger.info(f"=== Prune Completed (removed {removed}, failed {failed}, history marked {marked}, unlinked {unlinked}) ===")
    return {
        "candidates": candidates,
        "observing": result["observing"],
        "new_baseline": result["new_baseline"],
        "waiting": result["waiting"],
        "removed": removed,
        "failed": failed,
        "marked": marked,
    }
