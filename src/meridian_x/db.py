import json
import logging
import sqlite3
from pathlib import Path
from typing import Iterable, Set

logger = logging.getLogger(__name__)

DEFAULT_DB_PATH = "data/meridian.db"


class MeridianDB:
    def __init__(self, db_path: str | Path | None = None):
        self.db_path = Path(db_path) if db_path else Path(DEFAULT_DB_PATH)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self.init_db()

    def get_connection(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.db_path)
        conn.execute("PRAGMA journal_mode=WAL;")
        conn.execute("PRAGMA synchronous=NORMAL;")
        conn.row_factory = sqlite3.Row
        return conn

    def init_db(self) -> None:
        with self.get_connection() as conn:
            conn.executescript("""
                CREATE TABLE IF NOT EXISTS download_history (
                    id TEXT PRIMARY KEY,
                    source TEXT NOT NULL,
                    downloaded_at DATETIME DEFAULT CURRENT_TIMESTAMP
                );
                CREATE INDEX IF NOT EXISTS idx_history_source ON download_history(source);
                CREATE INDEX IF NOT EXISTS idx_history_downloaded_at ON download_history(downloaded_at);

                CREATE TABLE IF NOT EXISTS torrent_snapshots (
                    infohash TEXT PRIMARY KEY,
                    size INTEGER NOT NULL,
                    downloaded_ever INTEGER NOT NULL,
                    seen_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS jav_metadata (
                    code TEXT PRIMARY KEY,
                    title TEXT,
                    makers TEXT,
                    actresses TEXT,
                    genres TEXT,
                    cover_url TEXT,
                    source_api TEXT,
                    raw_json TEXT,
                    updated_at DATETIME DEFAULT CURRENT_TIMESTAMP
                );
                CREATE INDEX IF NOT EXISTS idx_jav_updated ON jav_metadata(updated_at);

                CREATE TABLE IF NOT EXISTS west_metadata (
                    query_term TEXT PRIMARY KEY,
                    title TEXT,
                    studio TEXT,
                    performers TEXT,
                    tags TEXT,
                    release_date TEXT,
                    source_api TEXT,
                    raw_json TEXT,
                    updated_at DATETIME DEFAULT CURRENT_TIMESTAMP
                );
                CREATE INDEX IF NOT EXISTS idx_west_updated ON west_metadata(updated_at);

                CREATE TABLE IF NOT EXISTS actresses (
                    name TEXT PRIMARY KEY,
                    name_en TEXT,
                    region TEXT NOT NULL,
                    birthday TEXT,
                    height_cm INTEGER,
                    measurements TEXT,
                    debut TEXT,
                    debut_work TEXT,
                    label TEXT,
                    agency TEXT,
                    concept TEXT,
                    aliases TEXT,
                    source_url TEXT,
                    is_favorite INTEGER NOT NULL DEFAULT 0,
                    updated_at DATETIME DEFAULT CURRENT_TIMESTAMP
                );
                CREATE INDEX IF NOT EXISTS idx_actresses_region ON actresses(region);

                CREATE TABLE IF NOT EXISTS studios (
                    name TEXT PRIMARY KEY,
                    region TEXT NOT NULL,
                    aliases TEXT NOT NULL DEFAULT '[]',
                    updated_at DATETIME DEFAULT CURRENT_TIMESTAMP
                );
                CREATE INDEX IF NOT EXISTS idx_studios_region ON studios(region);

                CREATE TABLE IF NOT EXISTS retention_stats (
                    entity_type TEXT NOT NULL,
                    name TEXT NOT NULL,
                    kept_count INTEGER NOT NULL,
                    updated_at DATETIME DEFAULT CURRENT_TIMESTAMP,
                    PRIMARY KEY (entity_type, name)
                );
            """)
            # 구버전 download_history 마이그레이션 (infohash, pruned_at 컬럼 추가)
            history_cols = {row[1] for row in conn.execute("PRAGMA table_info(download_history)")}
            if "infohash" not in history_cols:
                conn.execute("ALTER TABLE download_history ADD COLUMN infohash TEXT")
            if "pruned_at" not in history_cols:
                conn.execute("ALTER TABLE download_history ADD COLUMN pruned_at TEXT")
            conn.execute("CREATE INDEX IF NOT EXISTS idx_history_infohash ON download_history(infohash)")

            # 구버전 actresses 테이블 마이그레이션 (name_en, is_favorite 컬럼 추가)
            cols = {row[1] for row in conn.execute("PRAGMA table_info(actresses)")}
            if "name_en" not in cols:
                conn.execute("ALTER TABLE actresses ADD COLUMN name_en TEXT")
            if "is_favorite" not in cols:
                conn.execute("ALTER TABLE actresses ADD COLUMN is_favorite INTEGER NOT NULL DEFAULT 0")
            conn.execute("CREATE INDEX IF NOT EXISTS idx_actresses_favorite ON actresses(is_favorite, region)")

    def get_download_history(self) -> Set[str]:
        with self.get_connection() as conn:
            rows = conn.execute("SELECT id FROM download_history WHERE pruned_at IS NULL").fetchall()
            return {row["id"] for row in rows}

    def save_retention_stats(
        self,
        actor_counts: dict[str, int],
        studio_counts: dict[str, int],
        prefix_counts: dict[str, int] | None = None,
    ) -> None:
        rows = (
            [("actor", k, int(v)) for k, v in actor_counts.items()]
            + [("studio", k, int(v)) for k, v in studio_counts.items()]
            + [("prefix", k, int(v)) for k, v in (prefix_counts or {}).items()]
        )
        with self.get_connection() as conn:
            conn.execute("DELETE FROM retention_stats")
            if rows:
                conn.executemany(
                    "INSERT INTO retention_stats (entity_type, name, kept_count) VALUES (?, ?, ?)",
                    rows,
                )

    def get_retention_stats(self) -> dict[str, dict[str, int]]:
        result: dict[str, dict[str, int]] = {"actor": {}, "studio": {}, "prefix": {}}
        with self.get_connection() as conn:
            rows = conn.execute("SELECT entity_type, name, kept_count FROM retention_stats").fetchall()
            for row in rows:
                etype = row["entity_type"]
                if etype in result:
                    result[etype][row["name"]] = int(row["kept_count"])
        return result

    def is_downloaded(self, torrent_id: str) -> bool:
        item = f"onejav:{torrent_id}" if ":" not in torrent_id else torrent_id
        with self.get_connection() as conn:
            row = conn.execute(
                "SELECT 1 FROM download_history WHERE id = ? AND pruned_at IS NULL", (item,)
            ).fetchone()
            return row is not None

    def add_download_history(
        self, torrent_ids: Iterable[str], infohash: str | None = None, reactivate: bool = True
    ) -> None:
        """수집 이력 기록. pruned 표시된 항목이 다시 수집되면 표시를 해제한다(reactivate=False면 건드리지 않음)."""
        to_insert = []
        for tid in torrent_ids:
            item = f"onejav:{tid}" if ":" not in tid else tid
            source = item.split(":", 1)[0]
            to_insert.append((item, source, infohash))

        with self.get_connection() as conn:
            conn.executemany(
                "INSERT OR IGNORE INTO download_history (id, source, infohash) VALUES (?, ?, ?)"
                if not reactivate else
                """
                INSERT INTO download_history (id, source, infohash) VALUES (?, ?, ?)
                ON CONFLICT(id) DO UPDATE SET
                    pruned_at = NULL,
                    infohash = COALESCE(excluded.infohash, download_history.infohash)
                """,
                to_insert,
            )

    def mark_pruned_by_infohash(self, infohash: str) -> int:
        """토렌트와 연결된 이력 행에 pruned 표시. infohash 컬럼 또는 jackett:<infohash> id로 연결한다."""
        with self.get_connection() as conn:
            cur = conn.execute(
                "UPDATE download_history SET pruned_at = CURRENT_TIMESTAMP "
                "WHERE pruned_at IS NULL AND (infohash = ? OR id = ?)",
                (infohash, f"jackett:{infohash}"),
            )
            return cur.rowcount

    def get_torrent_snapshots(self) -> dict[str, tuple[int, int, str]]:
        with self.get_connection() as conn:
            rows = conn.execute(
                "SELECT infohash, size, downloaded_ever, seen_at FROM torrent_snapshots"
            ).fetchall()
            return {
                row["infohash"]: (int(row["size"]), int(row["downloaded_ever"]), row["seen_at"])
                for row in rows
            }

    def upsert_torrent_snapshots(self, rows: Iterable[tuple[str, int, int, str]]) -> None:
        with self.get_connection() as conn:
            conn.executemany(
                "INSERT INTO torrent_snapshots (infohash, size, downloaded_ever, seen_at) VALUES (?, ?, ?, ?) "
                "ON CONFLICT(infohash) DO UPDATE SET size = excluded.size, "
                "downloaded_ever = excluded.downloaded_ever, seen_at = excluded.seen_at",
                list(rows),
            )

    def delete_torrent_snapshots(self, infohashes: Iterable[str]) -> None:
        with self.get_connection() as conn:
            conn.executemany("DELETE FROM torrent_snapshots WHERE infohash = ?", [(h,) for h in infohashes])

    def migrate_history_txt(self, history_file: str) -> int:
        path = Path(history_file)
        if not path.exists():
            return 0
        items = set()
        with open(path, "r", encoding="utf-8") as f:
            for line in f:
                item = line.strip()
                if item:
                    if ":" not in item:
                        item = "onejav:" + item
                    items.add(item)
        if items:
            self.add_download_history(items, reactivate=False)
        try:
            path.rename(path.with_suffix(path.suffix + ".bak"))
        except OSError as e:
            logger.warning(f"Failed to rename {path} to .bak: {e}")
        return len(items)

    def get_jav_metadata(self, code: str) -> dict | None:
        code_upper = code.upper()
        with self.get_connection() as conn:
            row = conn.execute(
                """SELECT *, json_extract(raw_json, '$.cast_checked') AS cast_checked
                   FROM jav_metadata WHERE code = ?""",
                (code_upper,),
            ).fetchone()
            if not row:
                return None
            return {
                "code": row["code"],
                "title": row["title"],
                "makers": json.loads(row["makers"]) if row["makers"] else [],
                "actresses": json.loads(row["actresses"]) if row["actresses"] else [],
                "genres": json.loads(row["genres"]) if row["genres"] else [],
                "cover_url": row["cover_url"],
                "source": row["source_api"],
                "cast_checked": bool(row["cast_checked"]),
            }

    def save_jav_metadata(self, code: str, metadata: dict) -> None:
        code_upper = code.upper()
        with self.get_connection() as conn:
            conn.execute(
                """
                INSERT OR REPLACE INTO jav_metadata 
                (code, title, makers, actresses, genres, cover_url, source_api, raw_json, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, CURRENT_TIMESTAMP)
                """,
                (
                    code_upper,
                    metadata.get("title"),
                    json.dumps(metadata.get("makers", []), ensure_ascii=False),
                    json.dumps(metadata.get("actresses", []), ensure_ascii=False),
                    json.dumps(metadata.get("genres", []), ensure_ascii=False),
                    metadata.get("cover_url"),
                    metadata.get("source", "none"),
                    json.dumps(metadata, ensure_ascii=False),
                ),
            )

    def get_all_jav_metadata(self) -> dict[str, dict]:
        with self.get_connection() as conn:
            rows = conn.execute("SELECT * FROM jav_metadata").fetchall()
            res = {}
            for row in rows:
                res[row["code"]] = {
                    "code": row["code"],
                    "title": row["title"],
                    "makers": json.loads(row["makers"]) if row["makers"] else [],
                    "actresses": json.loads(row["actresses"]) if row["actresses"] else [],
                    "genres": json.loads(row["genres"]) if row["genres"] else [],
                    "cover_url": row["cover_url"],
                    "source": row["source_api"],
                }
            return res

    def get_west_metadata(self, query_term: str) -> dict | None:
        term = query_term.strip()
        with self.get_connection() as conn:
            row = conn.execute("SELECT * FROM west_metadata WHERE query_term = ?", (term,)).fetchone()
            if not row:
                return None
            return {
                "query_term": row["query_term"],
                "title": row["title"],
                "studio": row["studio"],
                "performers": json.loads(row["performers"]) if row["performers"] else [],
                "tags": json.loads(row["tags"]) if row["tags"] else [],
                "date": row["release_date"],
                "source": row["source_api"],
            }

    def save_west_metadata(self, query_term: str, metadata: dict) -> None:
        term = query_term.strip()
        with self.get_connection() as conn:
            conn.execute(
                """
                INSERT OR REPLACE INTO west_metadata 
                (query_term, title, studio, performers, tags, release_date, source_api, raw_json, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, CURRENT_TIMESTAMP)
                """,
                (
                    term,
                    metadata.get("title"),
                    metadata.get("studio"),
                    json.dumps(metadata.get("performers", []), ensure_ascii=False),
                    json.dumps(metadata.get("tags", []), ensure_ascii=False),
                    metadata.get("date"),
                    metadata.get("source", "none"),
                    json.dumps(metadata, ensure_ascii=False),
                ),
            )

    def get_all_west_metadata(self) -> dict[str, dict]:
        with self.get_connection() as conn:
            rows = conn.execute("SELECT * FROM west_metadata").fetchall()
            res = {}
            for row in rows:
                res[row["query_term"]] = {
                    "query_term": row["query_term"],
                    "title": row["title"],
                    "studio": row["studio"],
                    "performers": json.loads(row["performers"]) if row["performers"] else [],
                    "tags": json.loads(row["tags"]) if row["tags"] else [],
                    "date": row["release_date"],
                    "source": row["source_api"],
                }
            return res

    @staticmethod
    def _clean_aliases(aliases: Iterable[str] | str | None) -> list[str]:
        if not aliases:
            return []
        if isinstance(aliases, str):
            aliases = [aliases]
        cleaned: list[str] = []
        for item in aliases:
            if not isinstance(item, str):
                continue
            val = item.strip()
            if val and val not in cleaned:
                cleaned.append(val)
        return cleaned

    def save_actress(self, profile: dict) -> None:
        """즐겨찾기 배우 프로필 upsert. aliases는 JSON으로 저장하며, is_favorite 미지정 시 기존 값을 보존."""
        with self.get_connection() as conn:
            existing = conn.execute(
                "SELECT name, is_favorite FROM actresses WHERE LOWER(name) = LOWER(?)",
                (profile["name"],),
            ).fetchone()
            canonical_name = existing["name"] if existing else profile["name"]
            if "is_favorite" in profile:
                is_fav = 1 if profile["is_favorite"] else 0
            else:
                is_fav = int(existing["is_favorite"]) if existing else 0
            aliases = self._clean_aliases(profile.get("aliases", []))
            conn.execute(
                """
                INSERT OR REPLACE INTO actresses
                (name, name_en, region, birthday, height_cm, measurements, debut, debut_work,
                 label, agency, concept, aliases, source_url, is_favorite, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, CURRENT_TIMESTAMP)
                """,
                (
                    canonical_name,
                    profile.get("name_en"),
                    profile.get("region"),
                    profile.get("birthday"),
                    profile.get("height_cm"),
                    profile.get("measurements"),
                    profile.get("debut"),
                    profile.get("debut_work"),
                    profile.get("label"),
                    profile.get("agency"),
                    profile.get("concept"),
                    json.dumps(aliases, ensure_ascii=False),
                    profile.get("source_url"),
                    is_fav,
                ),
            )

    def get_actress(self, name: str) -> dict | None:
        with self.get_connection() as conn:
            row = conn.execute(
                "SELECT * FROM actresses WHERE LOWER(name) = LOWER(?)", (name,)
            ).fetchone()
            if not row:
                return None
            return {
                "name": row["name"],
                "name_en": row["name_en"],
                "region": row["region"],
                "birthday": row["birthday"],
                "height_cm": row["height_cm"],
                "measurements": row["measurements"],
                "debut": row["debut"],
                "debut_work": row["debut_work"],
                "label": row["label"],
                "agency": row["agency"],
                "concept": row["concept"],
                "aliases": json.loads(row["aliases"]) if row["aliases"] else [],
                "source_url": row["source_url"],
                "is_favorite": bool(row["is_favorite"]),
            }

    def get_all_actresses(self, region: str | None = None) -> list[dict]:
        with self.get_connection() as conn:
            if region:
                rows = conn.execute(
                    "SELECT name FROM actresses WHERE region = ? ORDER BY name",
                    (region.upper(),),
                ).fetchall()
            else:
                rows = conn.execute("SELECT name FROM actresses ORDER BY name").fetchall()
            return [r for row in rows if (r := self.get_actress(row["name"])) is not None]

    def add_favorite_actor(
        self,
        name: str,
        region: str | None = None,
        aliases: list[str] | None = None,
    ) -> dict:
        clean_name = name.strip()
        if not clean_name:
            raise ValueError("Actor name must not be empty")
        existing = self.get_actress(clean_name)
        if existing:
            target_region = region.strip().upper() if region and region.strip() else existing["region"].upper()
            merged_aliases = self._clean_aliases([*existing.get("aliases", []), *self._clean_aliases(aliases)])
            profile = {
                **existing,
                "name": existing["name"],
                "region": target_region,
                "aliases": merged_aliases,
                "is_favorite": True,
            }
            self.save_actress(profile)
            return self.get_actress(existing["name"])  # type: ignore[return-value]

        if not region or not region.strip():
            raise ValueError(f"region is required when adding new actor '{clean_name}'")
        target_region = region.strip().upper()
        profile = {
            "name": clean_name,
            "name_en": clean_name,
            "region": target_region,
            "aliases": self._clean_aliases(aliases),
            "is_favorite": True,
        }
        self.save_actress(profile)
        return self.get_actress(clean_name)  # type: ignore[return-value]

    def remove_favorite_actor(self, name: str, purge: bool = False) -> bool:
        with self.get_connection() as conn:
            row = conn.execute(
                "SELECT name FROM actresses WHERE LOWER(name) = LOWER(?)", (name.strip(),)
            ).fetchone()
            if not row:
                return False
            canonical = row["name"]
            if purge:
                conn.execute("DELETE FROM actresses WHERE name = ?", (canonical,))
            else:
                conn.execute(
                    "UPDATE actresses SET is_favorite = 0, updated_at = CURRENT_TIMESTAMP WHERE name = ?",
                    (canonical,),
                )
            return True

    def get_favorite_actors(self, region: str | None = None) -> list[str]:
        with self.get_connection() as conn:
            if region:
                rows = conn.execute(
                    "SELECT name FROM actresses WHERE is_favorite = 1 AND region = ? ORDER BY name",
                    (region.upper(),),
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT name FROM actresses WHERE is_favorite = 1 ORDER BY name"
                ).fetchall()
            return [row["name"] for row in rows]

    def get_favorite_actor_aliases(self, region: str | None = None) -> dict[str, list[str]]:
        with self.get_connection() as conn:
            if region:
                rows = conn.execute(
                    "SELECT name, aliases FROM actresses WHERE is_favorite = 1 AND region = ? ORDER BY name",
                    (region.upper(),),
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT name, aliases FROM actresses WHERE is_favorite = 1 ORDER BY name"
                ).fetchall()
            result: dict[str, list[str]] = {}
            for row in rows:
                parsed = json.loads(row["aliases"]) if row["aliases"] else []
                cleaned = self._clean_aliases(parsed)
                if cleaned:
                    result[row["name"]] = cleaned
            return result

    def list_favorite_actors_detail(self, region: str | None = None) -> list[dict]:
        names = self.get_favorite_actors(region=region)
        return [r for n in names if (r := self.get_actress(n)) is not None]

    def save_studio(
        self,
        name: str,
        region: str,
        aliases: list[str] | None = None,
        merge_aliases: bool = True,
    ) -> dict:
        clean_name = name.strip()
        if not clean_name:
            raise ValueError("Studio name must not be empty")
        if not region or not region.strip():
            raise ValueError("region is required for studio")
        target_region = region.strip().upper()
        incoming = self._clean_aliases(aliases)

        with self.get_connection() as conn:
            existing = conn.execute(
                "SELECT name, aliases FROM studios WHERE LOWER(name) = LOWER(?)",
                (clean_name,),
            ).fetchone()
            canonical = existing["name"] if existing else clean_name
            if existing and merge_aliases:
                prev = json.loads(existing["aliases"]) if existing["aliases"] else []
                final_aliases = self._clean_aliases([*prev, *incoming])
            else:
                final_aliases = incoming if incoming else [canonical.lower()]
            if not final_aliases:
                final_aliases = [canonical.lower()]

            conn.execute(
                """
                INSERT OR REPLACE INTO studios (name, region, aliases, updated_at)
                VALUES (?, ?, ?, CURRENT_TIMESTAMP)
                """,
                (canonical, target_region, json.dumps(final_aliases, ensure_ascii=False)),
            )
            return {"name": canonical, "region": target_region, "aliases": final_aliases}

    def remove_studio(self, name: str) -> bool:
        with self.get_connection() as conn:
            row = conn.execute(
                "SELECT name FROM studios WHERE LOWER(name) = LOWER(?)", (name.strip(),)
            ).fetchone()
            if not row:
                return False
            conn.execute("DELETE FROM studios WHERE name = ?", (row["name"],))
            return True

    def get_studios(self, region: str | None = None) -> dict[str, list[str]]:
        with self.get_connection() as conn:
            if region:
                rows = conn.execute(
                    "SELECT name, aliases FROM studios WHERE region = ? ORDER BY name",
                    (region.upper(),),
                ).fetchall()
            else:
                rows = conn.execute("SELECT name, aliases FROM studios ORDER BY name").fetchall()
            return {
                row["name"]: self._clean_aliases(json.loads(row["aliases"]) if row["aliases"] else [])
                for row in rows
            }

    def list_studios_detail(self, region: str | None = None) -> list[dict]:
        with self.get_connection() as conn:
            if region:
                rows = conn.execute(
                    "SELECT name, region, aliases FROM studios WHERE region = ? ORDER BY region, name",
                    (region.upper(),),
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT name, region, aliases FROM studios ORDER BY region, name"
                ).fetchall()
            return [
                {
                    "name": row["name"],
                    "region": row["region"],
                    "aliases": self._clean_aliases(json.loads(row["aliases"]) if row["aliases"] else []),
                }
                for row in rows
            ]

    def migrate_classify_config(self, classify_cfg: dict) -> dict[str, int]:
        actor_count = 0
        studio_count = 0
        aliases_map = classify_cfg.get("artist_aliases", {})
        if not isinstance(aliases_map, dict):
            aliases_map = {}

        artists_cfg = classify_cfg.get("artists", {})
        if isinstance(artists_cfg, dict):
            for reg, names in artists_cfg.items():
                if not isinstance(names, list):
                    continue
                for actor_name in names:
                    raw_aliases = aliases_map.get(actor_name, [])
                    alias_list = raw_aliases if isinstance(raw_aliases, list) else [raw_aliases]
                    self.add_favorite_actor(actor_name, region=reg, aliases=alias_list)
                    actor_count += 1

        studios_cfg = classify_cfg.get("studios", {})
        if isinstance(studios_cfg, dict):
            for reg, studio_dict in studios_cfg.items():
                if not isinstance(studio_dict, dict):
                    continue
                for st_name, raw_aliases in studio_dict.items():
                    alias_list = raw_aliases if isinstance(raw_aliases, list) else [raw_aliases]
                    self.save_studio(st_name, region=reg, aliases=alias_list, merge_aliases=True)
                    studio_count += 1

        return {"actors": actor_count, "studios": studio_count}

    def migrate_json_caches(
        self,
        jav_json: str | Path | None = None,
        west_json: str | Path | None = None,
    ) -> dict:
        jav_count = 0
        west_count = 0
        if jav_json:
            jpath = Path(jav_json)
            if jpath.exists():
                try:
                    with open(jpath, "r", encoding="utf-8") as f:
                        data = json.load(f)
                        if isinstance(data, dict):
                            for k, v in data.items():
                                if isinstance(v, dict):
                                    self.save_jav_metadata(k, v)
                                    jav_count += 1
                    jpath.rename(jpath.with_suffix(jpath.suffix + ".bak"))
                except Exception as e:
                    logger.warning(f"Failed to migrate legacy JAV cache from {jav_json}: {e}")

        if west_json:
            wpath = Path(west_json)
            if wpath.exists():
                try:
                    with open(wpath, "r", encoding="utf-8") as f:
                        data = json.load(f)
                        if isinstance(data, dict):
                            for k, v in data.items():
                                if isinstance(v, dict):
                                    self.save_west_metadata(k, v)
                                    west_count += 1
                    wpath.rename(wpath.with_suffix(wpath.suffix + ".bak"))
                except Exception as e:
                    logger.warning(f"Failed to migrate legacy West cache from {west_json}: {e}")

        return {"jav_migrated": jav_count, "west_migrated": west_count}


