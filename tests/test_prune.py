from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import MagicMock

from meridian_x.prune import classify_torrents, run_prune

NOW = datetime(2026, 12, 5, 14, 0, tzinfo=timezone.utc)


def row(infohash, size=1000, downloaded=0, started=True, seeders=5, sending=0, active_seconds=3600,
        connected=0, downloading=True):
    return {
        "infohash": infohash, "name": f"name-{infohash}", "size": size, "downloaded_ever": downloaded,
        "started": started, "seeders_max": seeders, "peers_sending": sending, "active_seconds": active_seconds,
        "peers_connected": connected, "downloading": downloading,
    }


def iso(hours_ago):
    return (NOW - timedelta(hours=hours_ago)).isoformat()


def torrent(infohash, seeders=5, sending=0, size=1000, downloaded=0, started=True, downloading_seconds=3600):
    t = MagicMock()
    t.info_hash, t.name, t.id = infohash, f"name-{infohash}", abs(hash(infohash)) % 1000
    t.is_finished = False
    t.tracker_stats = [] if seeders is None else [SimpleNamespace(seeder_count=seeders, last_announce_succeeded=True)]
    t.fields = {
        "isFinished": False, "status": 4 if started else 3,
        "isFinished": False, "startDate": NOW.timestamp() - 7200 if started else 0,
        "addedDate": NOW.timestamp() - 86400, "secondsDownloading": downloading_seconds,
        "peersSendingToUs": sending, "downloadedEver": downloaded, "sizeWhenDone": size,
    }
    return t


def test_zero_seeders_are_candidates_regardless_of_age_or_progress():
    torrents = [
        row("dead_pending", started=False, seeders=0),
        row("dead_high_progress", downloaded=990, seeders=0),
        row("dead_fresh", seeders=0, active_seconds=120),
        row("zero_seeders_but_receiving", seeders=0, sending=2),
        row("seeders_unknown", seeders=None),
        row("pending_live", started=False, seeders=5),
    ]
    result = classify_torrents(torrents, {}, now=NOW, days=1.0, min_progress=1.0)
    assert [c["infohash"] for c in result["candidates"]] == ["dead_pending", "dead_high_progress"]
    assert result["candidates"][0]["reason"] == "시더 0"
    assert result["waiting"] == 1
    assert result["new_baseline"] == 3


def test_progress_rule_uses_snapshot_window():
    snapshots = {
        "stale": (1000, 100, iso(26)), "slow": (1000, 100, iso(26)), "moved": (1000, 100, iso(26)),
        "young": (1000, 100, iso(3)), "nometa": (0, 0, iso(26)), "reset": (1000, 500, iso(26)),
    }
    torrents = [
        row("stale", downloaded=100), row("slow", downloaded=105), row("moved", downloaded=150),
        row("young", downloaded=100), row("nometa", size=0), row("reset", downloaded=20), row("new", downloaded=10),
    ]
    result = classify_torrents(torrents, snapshots, now=NOW, days=1.0, min_progress=1.0)
    assert [c["infohash"] for c in result["candidates"]] == ["stale", "slow", "nometa"]
    assert result["candidates"][1]["progress_pct"] == 0.5
    assert result["observing"] == 1 and result["new_baseline"] == 1
    assert {h: v[1] for h, v in result["upserts"].items()} == {"moved": 150, "reset": 20, "new": 10}


def _env(mocker, torrents, snapshots=None):
    db = MagicMock()
    db.get_torrent_snapshots.return_value = snapshots or {}
    db.mark_pruned_by_infohash.return_value = 1
    tx = MagicMock()
    tx.list_torrents.return_value = torrents
    mocker.patch("meridian_x.prune.load_config", return_value={"transmission": {"rpc_url": "http://tx/transmission/rpc"}})
    mocker.patch("meridian_x.prune.MeridianDB", return_value=db)
    mocker.patch("meridian_x.prune.TransmissionClient", return_value=tx)
    mocker.patch("meridian_x.prune._now", return_value=NOW)
    return db, tx


def test_run_prune_preview_reports_without_deleting(mocker):
    t = torrent("dead", seeders=0)
    db, tx = _env(mocker, [t])
    result = run_prune()
    assert [c["infohash"] for c in result["candidates"]] == ["dead"]
    tx.remove_torrent.assert_not_called()
    db.mark_pruned_by_infohash.assert_not_called()


def test_run_prune_apply_removes_torrent_and_marks_history(mocker):
    t = torrent("dead", seeders=0)
    db, tx = _env(mocker, [t])
    result = run_prune(apply=True)
    tx.remove_torrent.assert_called_once_with(t.id, delete_data=True)
    db.mark_pruned_by_infohash.assert_called_once_with("dead")
    db.delete_torrent_snapshots.assert_called_once_with(["dead"])
    assert result["removed"] == 1 and result["marked"] == 1


def test_run_prune_apply_keeps_data_when_requested(mocker):
    t = torrent("dead", seeders=0)
    db, tx = _env(mocker, [t])
    run_prune(apply=True, keep_data=True)
    tx.remove_torrent.assert_called_once_with(t.id, delete_data=False)


def test_run_prune_keeps_history_when_removal_fails(mocker):
    t = torrent("dead", seeders=0)
    db, tx = _env(mocker, [t])
    tx.remove_torrent.side_effect = RuntimeError("rpc down")
    result = run_prune(apply=True)
    db.mark_pruned_by_infohash.assert_not_called()
    db.delete_torrent_snapshots.assert_not_called()
    assert result["removed"] == 0 and result["failed"] == 1


def test_run_prune_records_baseline_for_healthy_torrent(mocker):
    t = torrent("alive", seeders=30, sending=4, downloaded=400, downloading_seconds=3600)
    db, tx = _env(mocker, [t])
    result = run_prune()
    assert result["candidates"] == [] and result["new_baseline"] == 1
    db.upsert_torrent_snapshots.assert_called_once()
    assert db.upsert_torrent_snapshots.call_args.args[0][0][0] == "alive"


def test_run_prune_drops_snapshots_of_finished_or_removed_torrents(mocker):
    db, tx = _env(mocker, [], snapshots={"ghost": (1000, 10, iso(26))})
    run_prune()
    db.delete_torrent_snapshots.assert_called_once_with(["ghost"])


def test_metadata_arrival_rebaselines_instead_of_pruning():
    snapshots = {"grew": (0, 0, iso(26)), "trickle": (0, 0, iso(26))}
    torrents = [row("grew", downloaded=600), row("trickle", downloaded=5)]
    result = classify_torrents(torrents, snapshots, now=NOW, days=1.0, min_progress=1.0)
    assert result["candidates"] == []
    assert result["new_baseline"] == 2
    assert set(result["upserts"]) == {"grew", "trickle"}


def test_progress_rule_applies_only_to_downloading_torrents():
    snapshots = {"paused": (1000, 400, iso(48)), "queued": (1000, 100, iso(48))}
    torrents = [row("paused", downloaded=400, downloading=False), row("queued", downloaded=100, downloading=False)]
    result = classify_torrents(torrents, snapshots, now=NOW, days=1.0, min_progress=1.0)
    assert result["candidates"] == []
    assert result["waiting"] == 2


def test_zero_seeders_with_connected_peers_waits_for_progress_rule():
    torrents = [row("zero_but_connected", downloaded=540, seeders=0, connected=2)]
    result = classify_torrents(torrents, {}, now=NOW, days=1.0, min_progress=1.0)
    assert result["candidates"] == []
    assert result["new_baseline"] == 1


def test_collect_rows_ignores_trackers_whose_announce_failed(mocker):
    t = torrent("x", seeders=None)
    t.tracker_stats = [SimpleNamespace(seeder_count=0, last_announce_succeeded=False)]
    db, tx = _env(mocker, [t])
    assert run_prune()["candidates"] == []


def test_run_prune_marks_history_when_removal_timed_out_after_deleting(mocker):
    t = torrent("dead", seeders=0)
    db, tx = _env(mocker, [t])

    def remove_then_timeout(*args, **kwargs):
        tx.list_torrents.return_value = []
        raise TimeoutError("rpc timeout")

    tx.remove_torrent.side_effect = remove_then_timeout
    result = run_prune(apply=True)
    db.mark_pruned_by_infohash.assert_called_once_with("dead")
    assert result["removed"] == 1 and result["failed"] == 0


def done_torrent(infohash, filename, size=1000):
    t = MagicMock()
    t.info_hash, t.name, t.id = infohash, f"done-{infohash}", abs(hash(infohash)) % 1000
    t.fields = {"isFinished": True}
    t.get_files.return_value = [SimpleNamespace(name=filename, size=size)]
    return t


def test_missing_data_reports_finished_torrents_whose_largest_file_is_gone(mocker):
    gone, kept = done_torrent("gone", "Release/moved-away.mp4"), done_torrent("kept", "still-here.mp4")
    db, tx = _env(mocker, [gone, kept])
    mocker.patch("meridian_x.prune._existing_basenames", return_value={"still-here.mp4"})
    result = run_prune(missing_data=True)
    assert [m["name"] for m in result["missing"]] == ["done-gone"]
    assert result["candidates"] == []
    tx.remove_torrent.assert_not_called()


def test_missing_data_apply_removes_from_transmission_only(mocker):
    gone = done_torrent("gone", "x.mp4")
    db, tx = _env(mocker, [gone])
    mocker.patch("meridian_x.prune._existing_basenames", return_value=set())
    result = run_prune(missing_data=True, apply=True)
    tx.remove_torrent.assert_called_once_with(gone.id, delete_data=False)
    db.mark_pruned_by_infohash.assert_not_called()
    db.delete_torrent_snapshots.assert_not_called()
    assert result["removed_missing"] == 1


def test_missing_data_disabled_by_default(mocker):
    gone = done_torrent("gone", "x.mp4")
    db, tx = _env(mocker, [gone])
    spy = mocker.patch("meridian_x.prune._existing_basenames")
    result = run_prune(apply=True)
    spy.assert_not_called()
    tx.remove_torrent.assert_not_called()
    assert result["missing"] == [] and result["removed_missing"] == 0


def test_missing_data_ignores_files_renamed_by_ad_prefix_cleanup(mocker):
    renamed = done_torrent("renamed", "folder/4k688.com@MUFR-010.mp4")
    db, tx = _env(mocker, [renamed])
    mocker.patch("meridian_x.prune._existing_basenames", return_value={"MUFR-010.mp4"})
    mocker.patch("meridian_x.prune.load_config", return_value={
        "transmission": {"rpc_url": "http://tx/transmission/rpc"},
        "classify": {"clean_prefixes": ["4k688.com@", "hhd800.com@"]},
    })
    result = run_prune(missing_data=True, apply=True)
    assert result["missing"] == []
    tx.remove_torrent.assert_not_called()


def test_missing_data_mode_leaves_stalled_candidates_untouched(mocker):
    stalled = torrent("stalled", seeders=0)
    gone = done_torrent("gone", "x.mp4")
    db, tx = _env(mocker, [stalled, gone])
    mocker.patch("meridian_x.prune._existing_basenames", return_value=set())
    result = run_prune(missing_data=True, apply=True)
    assert [c["infohash"] for c in result["candidates"]] == []
    tx.remove_torrent.assert_called_once_with(gone.id, delete_data=False)
    db.mark_pruned_by_infohash.assert_not_called()
    db.upsert_torrent_snapshots.assert_not_called()
