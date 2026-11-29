# Design Spec: DB-Managed Favorites (Actors, Aliases, Studios/Labels)

**Date:** 2026-11-29  
**Topic:** Migrate dynamic collection domain data (favorite actors, aliases, studios/labels) from `config/settings.json` to SQLite (`data/meridian.db`) and provide CLI management commands.

---

## 1. Intent & Why

Currently, favorite actors (`classify.artists`), name aliases (`classify.artist_aliases`), and studio/label mappings (`classify.studios`) live inside `config/settings.json` alongside static infrastructure settings (SSH host, Transmission/Jellyfin credentials, proxy URLs, file filters), while actor profiles (`actresses`), download history, and retention stats live in `data/meridian.db`.

Every time an actor or studio is added or removed, multiple places (`config/settings.json`, `config/settings.json.example`, `config/settings.json.sops`, and optionally `meridian.db:actresses`) must be updated manually. Moving frequently changing collection entities (models/actors, aliases, studios/labels) into `meridian.db` leaves `settings.json` strictly for rarely changing infrastructure and runtime configuration, while giving both human and AI operators safe one-line CLI commands.

---

## 2. Goals, Non-Goals, and Anti-Goals

### Goals
1. **Single Source of Truth in SQLite (`data/meridian.db`)**:
   - Store favorite actor status and aliases directly in the existing `actresses` table (`is_favorite` column + existing `aliases` JSON column).
   - Store studio/label canonical names, regions (`WEST` / `JPN`), and match aliases in a new `studios` table.
2. **Clean Config Separation**:
   - Remove `artists`, `artist_aliases`, and `studios` from `config/settings.json` and `config/settings.json.example` after migrating existing entries into `data/meridian.db`, leaving only static rules (`video_extensions`, `delete_extensions`, `delete_keywords`, `clean_prefixes`, etc.) in `settings.json`.
   - Re-encrypt `config/settings.json.sops` after cleaning `config/settings.json`.
3. **CLI Management Commands**:
   - Provide `meridian actor` (`list`, `add`, `rm`) and `meridian studio` (`list`, `add`, `rm`) subcommands to inspect and mutate favorites/aliases without raw SQL.
4. **Unified Consumer Integration & Test Compatibility**:
   - Route all runtime lookups (`classify.py`, `core.py:score_taste`, `report.py`, `sources/*`) through shared helpers backed by `MeridianDB`, while preserving inline `config["classify"]` dict fallback when explicit test dicts are passed without a DB.

### Non-Goals
- Building a web UI or interactive TUI for managing actors/studios.
- Moving static file-hygiene settings (`video_extensions`, `clean_prefixes`, `delete_keywords`, `transmission`, `jellyfin`, `proxy`) into SQLite.
- Automatic two-way syncing back into `config/settings.json`.

### Anti-Goals
- Duplicating actor names or aliases across separate `actresses` and `favorite_actors` tables.
- Breaking unit tests that pass synthetic inline `config = {"classify": {"artists": ...}}` dicts without touching disk/SQLite.
- Deleting historical profile metadata (`birthday`, `debut_work`, etc.) from `actresses` when un-favoriting an actor via `meridian actor rm` (default behavior should unset `is_favorite = 0` rather than destroying profile data, unless `--purge` is requested).

---

## 3. Constraints

- Python 3.12+, `sqlite3` stdlib (`MeridianDB` in `src/meridian_x/db.py`).
- `data/meridian.db` is gitignored local state; schema migrations in `MeridianDB._init_db()` must be idempotent (`CREATE TABLE IF NOT EXISTS`, `PRAGMA table_info` column check).
- Canonical actor folder names follow English `First Last` (or uppercase stage name like `MINAMO`), with Kanji/Kana or alternate spellings stored in `aliases` JSON array.
- Static security checks (`bandit -r src -ll`) and full test suite (`uv run pytest tests/ -v`) must pass.

---

## 4. Approaches Considered

### Approach A (Selected): Extend `actresses` + Add `studios` Table in `meridian.db`
- Add `is_favorite INTEGER NOT NULL DEFAULT 0` to `actresses` and reuse its `name`, `region`, and `aliases` columns.
- Add a `studios` table (`name TEXT PRIMARY KEY`, `region TEXT NOT NULL`, `aliases TEXT`, `updated_at DATETIME`).
- Provide `meridian actor` and `meridian studio` CLI subcommands plus an idempotent migration from `settings.json`.
- **Trade-offs**: Eliminates duplication between profile metadata and classification rules; requires keeping `data/meridian.db` backed up outside git since `settings.json` no longer holds the lists.

### Approach B: Separate `favorite_actors` and `favorite_studios` Tables
- Leave `actresses` untouched and create two new tables dedicated to classification.
- **Rejected because**: Re-introduces duplication of actor names, regions, and aliases between `actresses` and `favorite_actors`.

### Approach C: Two-Way Mirroring Between `meridian.db` and `settings.json`
- Mutate both SQLite and `settings.json` (+ `sops`) on every CLI operation.
- **Rejected because**: Directly contradicts the goal of keeping `settings.json` free of frequently changing collection data.

---

## 5. Detailed Design

### 5.1 Database Schema & `MeridianDB` API (`src/meridian_x/db.py`)

1. **`actresses` Table Migration**:
   - In `MeridianDB._init_db()`, check `PRAGMA table_info(actresses)`:
     - If `is_favorite` is missing, run `ALTER TABLE actresses ADD COLUMN is_favorite INTEGER NOT NULL DEFAULT 0`.
   - Create index `CREATE INDEX IF NOT EXISTS idx_actresses_favorite ON actresses(is_favorite, region)`.
   - Note on existing rows during first schema upgrade: existing rows in `actresses` default to `0`, and the one-time migration step sets `is_favorite = 1` for every actor currently listed in `config/settings.json` (`classify.artists.JPN` and `classify.artists.WEST`), merging `classify.artist_aliases` into `actresses.aliases` (deduplicated, preserving order).

2. **`studios` Table**:
   ```sql
   CREATE TABLE IF NOT EXISTS studios (
       name TEXT PRIMARY KEY,
       region TEXT NOT NULL,
       aliases TEXT NOT NULL DEFAULT '[]',
       updated_at DATETIME DEFAULT CURRENT_TIMESTAMP
   );
   CREATE INDEX IF NOT EXISTS idx_studios_region ON studios(region);
   ```
   - `name`: Canonical folder/studio name (e.g. `"Vixen"`, `"Moodyz"`, `"kawaii"`).
   - `region`: `"WEST"` or `"JPN"` (uppercase).
   - `aliases`: JSON array of lowercase/alternate match tokens (e.g. `["vixen", "tushy", "blacked", "slayed", "deeper"]`).

3. **`MeridianDB` Methods**:
   - **Actors**:
     - `save_actress(profile: dict)`: Preserve existing fields and include `is_favorite` (defaulting to existing `is_favorite` if the row already exists and `is_favorite` is not explicitly in `profile`, or `0` for brand-new profile-only inserts).
     - `add_favorite_actor(name: str, region: str, aliases: list[str] | None = None) -> dict`: Upserts `actresses` row with `is_favorite = 1`, `region = region.upper()`, merging any new `aliases` into existing `aliases` without wiping existing profile columns (`birthday`, `debut_work`, etc.).
     - `remove_favorite_actor(name: str, purge: bool = False) -> bool`: Case-insensitive or exact match on `name`; if `purge=True`, deletes row; otherwise sets `is_favorite = 0`. Returns `True` if a row was updated/deleted.
     - `get_favorite_actors(region: str | None = None) -> list[str]`: Returns `name` list where `is_favorite = 1` (filtered by `region.upper()` if provided), ordered by `name`.
     - `get_favorite_actor_aliases(region: str | None = None) -> dict[str, list[str]]`: Returns `{name: aliases_list}` for rows where `is_favorite = 1` and `aliases` is non-empty.
   - **Studios**:
     - `save_studio(name: str, region: str, aliases: list[str] | None = None, merge_aliases: bool = True) -> dict`: Upserts studio row; normalizes `region` to uppercase; if `merge_aliases=True` and row exists, merges new aliases with existing ones; if `merge_aliases=False`, replaces `aliases`. Default alias `[name.lower()]` if none exists on creation.
     - `remove_studio(name: str) -> bool`: Deletes studio row, returning `True` if deleted.
     - `get_studios(region: str | None = None) -> dict[str, list[str]]`: Returns `{name: aliases_list}` (filtered by `region.upper()` if provided).
     - `list_studios_detail(region: str | None = None) -> list[dict]`: Returns `[{"name": ..., "region": ..., "aliases": [...]}]` ordered by `region, name`.
   - **Migration Helper**:
     - `migrate_classify_config(classify_cfg: dict) -> dict`: Idempotently imports `classify.artists` (`WEST`/`JPN`), `classify.artist_aliases`, and `classify.studios` (`WEST`/`JPN`) into `actresses` (`is_favorite=1`) and `studios`. Returns counts `{"actors": n_actors, "studios": n_studios}`.

### 5.2 Lookup Resolution Rules (`classify.py`, `core.py`, `collect.py`, `report.py`, `sources/*`)

*(Designer's call to preserve 100% unit-test isolation without leaking into live `data/meridian.db`)*:

1. **Resolution Priority in `classify.py` Helpers**:
   - `get_artist_folders(config: dict, region: str | None = None) -> list[str]`
   - `get_artist_aliases(config: dict, region: str | None = None) -> dict[str, list[str]]` *(new helper)*
   - `get_studio_mappings(config: dict, region: str | None = None) -> dict[str, list[str]]`
   - **Rule (Key-Presence Isolation)**:
     1. Check **key presence** in `classify = config.get("classify", {})`:
        - Actors: if `"artists" in classify` or `"artist_folders" in classify`, return solely from `classify` (even if the list/dict is empty `[]` / `{}`, so synthetic unit-test configs asserting fallback behavior never leak to a developer's live `data/meridian.db`).
        - Aliases: if `"artist_aliases" in classify` or `"artists" in classify` or `"artist_folders" in classify` (without `db_path`), return `classify.get("artist_aliases", {})` directly.
        - Studios: if `"studios" in classify` or `"studio_folders" in classify`, return solely from `classify` (even if empty).
     2. Otherwise (production `settings.json` where those keys have been removed, or test configs passing `db_path`), query `MeridianDB(db_path=config.get("db_path") or "data/meridian.db")` only if `config.get("db_path")` is explicitly set or the default DB file exists on disk (avoiding creating empty SQLite files during unrelated tests).

2. **Consumer Updates**:
   - `classify.py`: `_match_artist()` uses `get_artist_folders(config)` and `get_artist_aliases(config)`.
   - `core.py`: `score_taste()` uses `get_artist_folders(config)`, `get_artist_aliases(config)`, and `get_studio_mappings(config)` instead of reading `classify_cfg["artists"]` / `["artist_aliases"]` / `["studios"]` directly.
   - `collect.py`: `run_transmission()` and `run_favorite()` instantiate `MeridianDB(db_path=config.get("db_path"))` and forward `"db_path": config.get("db_path")` inside `effective_config` so custom/test DB paths propagate to `discover()` and `score_taste()`.
   - `report.py`: `library_survival()` uses `get_artist_folders(config, region="JPN")`, `get_artist_folders(config, region="WEST")`, and `get_studio_mappings(config, region="WEST")` instead of reading `config["classify"]` directly.
   - `sources/xxxclub.py`, `sources/sukebei.py`, `sources/torrentgalaxy.py`: Continue calling `get_artist_folders(config, region=...)` and `get_studio_mappings(config, region=...)`, and additionally include aliases from `get_artist_aliases(config, region=...)` in `is_whitelisted_title()` so Kanji/Kana or alternate performer names in RSS titles match consistently with `classify` and `score_taste`.

### 5.3 CLI Interface (`src/meridian_x/cli.py`)

Add two top-level subcommands to `meridian`:

1. **`meridian actor`**:
   - `meridian actor list [--region JPN|WEST]`  
     Prints count and table/list of favorite actors (`name`, `region`, `aliases`).
   - `meridian actor add <name> --region JPN|WEST [--alias <alias> ...]`  
     Adds/marks `<name>` as favorite in `meridian.db` and merges any `--alias` values (supports comma-separated or repeated `--alias`).
   - `meridian actor rm <name> [--purge]`  
     Unmarks `is_favorite = 0` (preserving profile metadata), or deletes row if `--purge` is given.

2. **`meridian studio`**:
   - `meridian studio list [--region JPN|WEST]`  
     Prints studios (`name`, `region`, `aliases`).
   - `meridian studio add <name> --region JPN|WEST [--alias <alias> ...] [--replace-aliases]`  
     Adds/updates studio and merges aliases (or replaces aliases with `--replace-aliases`).
   - `meridian studio rm <name>`  
     Deletes studio from `studios` table.

### 5.4 Data Migration & Config Cleanup

1. Run migration against live `data/meridian.db` importing all current `config/settings.json` `artists` (`JPN` + `WEST`), `artist_aliases`, and `studios` (`JPN` + `WEST`), verifying counts match 100% before modifying `settings.json`.
2. Remove `artists`, `artist_aliases`, and `studios` keys from `config/settings.json` and `config/settings.json.example`.
3. Re-encrypt `config/settings.json` → `config/settings.json.sops`.
4. Convert former `settings.json`-coupled tests in `tests/test_classify.py` (`test_dakota_doll_in_settings`, `test_exxxtrasmall_studio_classification`, `test_metart_network_consolidation`, `test_japanese_artists_classification`, `test_japanese_artists_favorite_list`, etc.) into self-contained temporary SQLite fixture tests (`tmp_path` + `db_path`) seeded via `MeridianDB`, so clean git clones and CI environments pass with zero dependency on gitignored `data/meridian.db` or committed seed files.
5. Update `.ai/RULES.md` and relevant `docs/` references to reflect that favorite actors, aliases, and studios are stored in `data/meridian.db` (`actresses.is_favorite`, `studios`) and managed via `meridian actor` / `meridian studio`.

---

## 6. Left to the Builder

- Exact CLI output formatting (plain aligned columns or compact lines via `logger.info` / `print`).
- Argparse subparser vs positional action parsing structure inside `src/meridian_x/cli.py` (matching existing CLI conventions in `cli.py`).
- Connection caching or lightweight memoization if needed (though single SQLite local queries on <200 rows take <1ms and need no complex cache invalidation).
