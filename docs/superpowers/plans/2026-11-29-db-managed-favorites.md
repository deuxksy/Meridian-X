# DB-Managed Favorites Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Migrate favorite actors, performer aliases, and studio/label mappings from `config/settings.json` into SQLite (`data/meridian.db`) as the single source of truth, wire all runtime consumers to DB-backed helpers, and add `meridian actor` / `meridian studio` CLI subcommands.

**Architecture:** Extend `MeridianDB` (`actresses.is_favorite` + new `studios` table) with idempotent schema migration and CRUD/import methods. Update `classify.py` lookup helpers (`get_artist_folders`, `get_artist_aliases`, `get_studio_mappings`) to read from `MeridianDB` whenever inline `config["classify"]` keys are absent, then route `core.py`, `collect.py`, `report.py`, and `sources/*` through those helpers and expose `actor` / `studio` CLI commands.

**Tech Stack:** Python 3.12+, `sqlite3` (stdlib), `argparse`, `pytest`, `sops`

**Spec:** `docs/superpowers/specs/2026-11-29-db-managed-favorites-design.md`

## Global Constraints

- Python 3.12+, `sqlite3` stdlib (`MeridianDB` in `src/meridian_x/db.py`).
- `data/meridian.db` is gitignored local state; schema migrations in `MeridianDB._init_db()` must be idempotent (`CREATE TABLE IF NOT EXISTS`, `PRAGMA table_info` column check).
- Canonical actor folder names follow English `First Last` (or uppercase stage name like `MINAMO`), with Kanji/Kana or alternate spellings stored in `aliases` JSON array.
- Un-favoriting via `meridian actor rm` unsets `is_favorite = 0` without deleting profile metadata unless `--purge` is passed.
- Inline `config["classify"]` key presence (`"artists"` / `"artist_folders"`, `"artist_aliases"`, `"studios"` / `"studio_folders"`) must isolate unit tests from any on-disk `data/meridian.db`, even when containers are empty.
- Static security checks (`bandit -r src -ll`) and full test suite (`uv run pytest tests/ -v`) must pass.

## Review Focus

- Calling `save_actress(profile)` without an `is_favorite` key on an already-favorited row must preserve `is_favorite = 1` instead of resetting it to `0`.
- Passing a case-different name (e.g. `"minamo"` or `"vixen"`) to `add_favorite_actor`, `remove_favorite_actor`, `save_studio`, or `remove_studio` must match and mutate the existing row rather than creating a case-duplicate or returning `False`.
- Passing whitespace-padded, empty, or duplicate alias strings (e.g. `[" 瀬戸環奈 ", "", "瀬戸環奈"]`) must strip whitespace, drop empties, and deduplicate while preserving order.
- Passing a synthetic config with explicit empty containers (`{"classify": {"artists": {"WEST": [], "JPN": []}, "studios": {"WEST": {}, "JPN": {}}}}`) when a populated SQLite DB exists must return empty results without leaking live DB entries.
- Running `meridian actor add <name>` without `--region` for a brand-new actor must fail cleanly with a clear error message rather than crashing on `NOT NULL constraint failed: actresses.region`.

---

### Task 1: Extend `MeridianDB` Schema and Favorites/Studios CRUD + Migration API

**Files:**
- Modify: `src/meridian_x/db.py:62-93,277-374`
- Test: `tests/test_db.py`

**Interfaces:**
- Produces on `MeridianDB`:
  - `save_actress(self, profile: dict) -> None` (preserves existing `is_favorite` when `is_favorite` not in `profile`)
  - `get_actress(self, name: str) -> dict | None` (includes `"is_favorite": bool`)
  - `add_favorite_actor(self, name: str, region: str | None = None, aliases: list[str] | None = None) -> dict` (raises `ValueError` if actor is new and `region` is missing)
  - `remove_favorite_actor(self, name: str, purge: bool = False) -> bool`
  - `get_favorite_actors(self, region: str | None = None) -> list[str]`
  - `get_favorite_actor_aliases(self, region: str | None = None) -> dict[str, list[str]]`
  - `list_favorite_actors_detail(self, region: str | None = None) -> list[dict]`
  - `save_studio(self, name: str, region: str, aliases: list[str] | None = None, merge_aliases: bool = True) -> dict`
  - `remove_studio(self, name: str) -> bool`
  - `get_studios(self, region: str | None = None) -> dict[str, list[str]]`
  - `list_studios_detail(self, region: str | None = None) -> list[dict]`
  - `migrate_classify_config(self, classify_cfg: dict) -> dict[str, int]` (returns `{"actors": int, "studios": int}`)

- [ ] **Step 1: Write failing unit tests in `tests/test_db.py` for schema migration, actor/studio CRUD, edge cases, and config migration**

```python
def test_favorite_actors_crud_and_profile_preservation(tmp_path):
    from meridian_x.db import MeridianDB

    db = MeridianDB(tmp_path / "meridian.db")
    # Seed profile first (not favorite yet)
    db.save_actress({
        "name": "Rena Miyashita",
        "region": "JPN",
        "birthday": "2002-07-15",
        "aliases": ["宮下玲奈"],
    })
    assert db.get_favorite_actors() == []

    # Mark favorite + merge new alias (strips/dedups empties)
    rec = db.add_favorite_actor("rena miyashita", aliases=[" 宮下玲奈 ", "", "れな"])
    assert rec["name"] == "Rena Miyashita"
    assert rec["is_favorite"] is True
    assert rec["birthday"] == "2002-07-15"
    assert rec["aliases"] == ["宮下玲奈", "れな"]

    # Re-saving profile without is_favorite preserves is_favorite=True
    db.save_actress({
        "name": "Rena Miyashita",
        "region": "JPN",
        "birthday": "2002-07-15",
        "aliases": ["宮下玲奈", "れな"],
    })
    assert db.get_favorite_actors("JPN") == ["Rena Miyashita"]
    assert db.get_favorite_actor_aliases("JPN") == {"Rena Miyashita": ["宮下玲奈", "れな"]}

    # Soft remove preserves profile
    assert db.remove_favorite_actor("RENA MIYASHITA", purge=False) is True
    assert db.get_favorite_actors() == []
    assert db.get_actress("Rena Miyashita")["birthday"] == "2002-07-15"

    # Purge deletes row
    assert db.remove_favorite_actor("Rena Miyashita", purge=True) is True
    assert db.get_actress("Rena Miyashita") is None


def test_add_new_favorite_actor_requires_region(tmp_path):
    import pytest
    from meridian_x.db import MeridianDB

    db = MeridianDB(tmp_path / "meridian.db")
    with pytest.raises(ValueError, match="region"):
        db.add_favorite_actor("New Actor")


def test_studios_crud_and_case_matching(tmp_path):
    from meridian_x.db import MeridianDB

    db = MeridianDB(tmp_path / "meridian.db")
    db.save_studio("Vixen", "west", aliases=["vixen", "tushy"])
    db.save_studio("vixen", "WEST", aliases=["slayed", " tushy ", ""], merge_aliases=True)
    assert db.get_studios("WEST") == {"Vixen": ["vixen", "tushy", "slayed"]}

    db.save_studio("Vixen", "WEST", aliases=["vixen"], merge_aliases=False)
    assert db.get_studios("WEST") == {"Vixen": ["vixen"]}

    assert db.remove_studio("VIXEN") is True
    assert db.get_studios() == {}


def test_migrate_classify_config_idempotent(tmp_path):
    from meridian_x.db import MeridianDB

    db = MeridianDB(tmp_path / "meridian.db")
    cfg = {
        "artists": {"JPN": ["Kanna Seto"], "WEST": ["Dakota Doll"]},
        "artist_aliases": {"Kanna Seto": ["瀬戸環奈"]},
        "studios": {"WEST": {"Vixen": ["vixen", "tushy"]}, "JPN": {"Moodyz": ["moodyz"]}},
    }
    counts = db.migrate_classify_config(cfg)
    assert counts == {"actors": 2, "studios": 2}
    assert db.get_favorite_actors("JPN") == ["Kanna Seto"]
    assert db.get_favorite_actor_aliases("JPN") == {"Kanna Seto": ["瀬戸環奈"]}
    assert db.get_studios("WEST") == {"Vixen": ["vixen", "tushy"]}
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `uv run pytest tests/test_db.py -k "favorite_actors or studios_crud or migrate_classify_config" -v`
Expected: FAIL (`AttributeError: 'MeridianDB' object has no attribute 'add_favorite_actor'`)

- [ ] **Step 3: Implement schema migration and CRUD/migration methods in `src/meridian_x/db.py`**

- In `_init_db()`:
  - Add `studios` table (`name TEXT PRIMARY KEY`, `region TEXT NOT NULL`, `aliases TEXT NOT NULL DEFAULT '[]'`, `updated_at DATETIME DEFAULT CURRENT_TIMESTAMP`) and `idx_studios_region`.
  - Check `PRAGMA table_info(actresses)`; if `"is_favorite"` not in columns, run `ALTER TABLE actresses ADD COLUMN is_favorite INTEGER NOT NULL DEFAULT 0`; create `idx_actresses_favorite ON actresses(is_favorite, region)`.
- Add helper `_clean_aliases(aliases: Iterable[str] | None) -> list[str]` that strips strings, drops empties, and deduplicates preserving order.
- Lookup existing rows with `LOWER(name) = LOWER(?)` in `add_favorite_actor`, `remove_favorite_actor`, `save_studio`, and `remove_studio` so canonical casing of an existing row is preserved.
- In `save_actress(profile)`, query existing `is_favorite` when `"is_favorite"` is omitted from `profile` so profile refreshes never clear favorite status.

- [ ] **Step 4: Run tests to verify they pass**

Run: `uv run pytest tests/test_db.py -v`
Expected: PASS

- [ ] **Step 5: Commit Task 1**

```bash
git add src/meridian_x/db.py tests/test_db.py
git commit -m "feat(db): add favorite actors column, studios table, and config migration API"
```

---

### Task 2: Wire `classify`, `core`, `collect`, `report`, and `sources/*` to DB-Backed Helpers

**Files:**
- Modify: `src/meridian_x/classify.py:94-175`
- Modify: `src/meridian_x/core.py:324-385`
- Modify: `src/meridian_x/collect.py:58-90,297-316`
- Modify: `src/meridian_x/report.py:120-125`
- Modify: `src/meridian_x/sources/xxxclub.py:14-38`
- Modify: `src/meridian_x/sources/sukebei.py:17-20,122-128`
- Modify: `src/meridian_x/sources/torrentgalaxy.py:17-20,140-146`
- Test: `tests/test_classify.py`, `tests/test_scoring.py`, `tests/test_sukebei.py`

**Interfaces:**
- Consumes from Task 1: `MeridianDB.get_favorite_actors`, `MeridianDB.get_favorite_actor_aliases`, `MeridianDB.get_studios`
- Produces in `src/meridian_x/classify.py`:
  - `get_artist_folders(config: dict, region: str | None = None) -> list[str]`
  - `get_artist_aliases(config: dict, region: str | None = None) -> dict[str, list[str]]`
  - `get_studio_mappings(config: dict, region: str | None = None) -> dict[str, list[str]]`

- [ ] **Step 1: Write failing tests for DB-backed resolution, empty-inline-key isolation, scoring, and source alias whitelisting**

Add to `tests/test_classify.py`:
```python
def test_db_backed_lookup_and_inline_isolation(tmp_path):
    from meridian_x.db import MeridianDB
    from meridian_x.classify import (
        get_artist_folders,
        get_artist_aliases,
        get_studio_mappings,
        classify_filename,
    )

    db_file = tmp_path / "meridian.db"
    db = MeridianDB(db_file)
    db.add_favorite_actor("Kanna Seto", region="JPN", aliases=["瀬戸環奈"])
    db.save_studio("Vixen", region="WEST", aliases=["vixen", "tushy"])

    # 1. Config without inline keys reads from DB
    db_cfg = {"db_path": str(db_file), "classify": {"video_extensions": [".mp4"]}}
    assert get_artist_folders(db_cfg, region="JPN") == ["Kanna Seto"]
    assert get_artist_aliases(db_cfg, region="JPN") == {"Kanna Seto": ["瀬戸環奈"]}
    assert get_studio_mappings(db_cfg, region="WEST") == {"Vixen": ["vixen", "tushy"]}
    assert classify_filename("SNOS-461.瀬戸環奈.mp4", db_cfg) == "Actors/Kanna Seto"
    assert classify_filename("Tushy.26.11.15.Scene.mp4", db_cfg) == "Vixen"

    # 2. Config with explicit empty inline keys NEVER leaks from populated DB
    isolated_cfg = {
        "db_path": str(db_file),
        "classify": {
            "artists": {"WEST": [], "JPN": []},
            "studios": {"WEST": {}, "JPN": {}},
        },
    }
    assert get_artist_folders(isolated_cfg) == []
    assert get_artist_aliases(isolated_cfg) == {}
    assert get_studio_mappings(isolated_cfg) == {}
    assert classify_filename("Tushy.26.11.15.Scene.mp4", isolated_cfg) == "West"
```

Add to `tests/test_sukebei.py`:
```python
def test_sukebei_whitelist_matches_db_actor_alias(tmp_path):
    from meridian_x.db import MeridianDB
    from meridian_x.sources.sukebei import is_whitelisted_title

    db_file = tmp_path / "meridian.db"
    db = MeridianDB(db_file)
    db.add_favorite_actor("Kanna Seto", region="JPN", aliases=["瀬戸環奈"])

    cfg = {"db_path": str(db_file), "classify": {}}
    assert is_whitelisted_title("[1080p] 瀬戸環奈 特別編", cfg) is True
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `uv run pytest tests/test_classify.py -k test_db_backed_lookup_and_inline_isolation tests/test_sukebei.py -k test_sukebei_whitelist_matches_db_actor_alias -v`
Expected: FAIL (`ImportError: cannot import name 'get_artist_aliases'`)

- [ ] **Step 3: Implement DB-backed helpers and update consumers**

- In `src/meridian_x/classify.py`:
  - Add `_resolve_db(config: dict) -> MeridianDB | None`: resolve `db_path = config.get("db_path") or "data/meridian.db"`; return `MeridianDB(db_path)` only if `config.get("db_path")` is set or `Path(db_path).exists()`, else `None`.
  - Update `get_artist_folders(config, region=None)`: if `"artists" in classify` or `"artist_folders" in classify`, use inline config; otherwise query `db.get_favorite_actors(region=region)` if `_resolve_db(config)` is not `None`.
  - Add `get_artist_aliases(config, region=None) -> dict[str, list[str]]`: if `"artist_aliases" in classify` or `"artists" in classify` or `"artist_folders" in classify`, return normalized `{k: list(v) if isinstance(v, list) else [v] for k, v in classify.get("artist_aliases", {}).items()}`; otherwise query `db.get_favorite_actor_aliases(region=region)`.
  - Update `get_studio_mappings(config, region=None)`: if `"studios" in classify` or `"studio_folders" in classify`, use inline config; otherwise query `db.get_studios(region=region)`.
  - Update `_match_artist()` to call `get_artist_aliases(config)`.
- In `src/meridian_x/core.py`:
  - Import `get_artist_folders`, `get_artist_aliases`, `get_studio_mappings` inside `score_taste()` and replace direct `classify_cfg.get("artists")` / `get("artist_aliases")` / `get("studios")` reads with those three helpers.
- In `src/meridian_x/collect.py`:
  - Pass `config.get("db_path")` into `MeridianDB(db_path=config.get("db_path"))` and include `"db_path": config.get("db_path")` in `effective_config` in both `run_transmission()` and `run_favorite()`.
- In `src/meridian_x/report.py`:
  - Replace lines 120–123 in `library_survival()` with `get_artist_folders(config, region="JPN")`, `get_artist_folders(config, region="WEST")`, and `get_studio_mappings(config, region="WEST")`.
- In `src/meridian_x/sources/xxxclub.py`, `sukebei.py`, and `torrentgalaxy.py`:
  - Import `get_artist_aliases` and add all alias strings for the source's region (`"WEST"` or `"JPN"`) into `keywords` inside `is_whitelisted_title()`.

- [ ] **Step 4: Run tests to verify they pass**

Run: `uv run pytest tests/test_classify.py tests/test_sukebei.py tests/test_collect.py -v`
Expected: PASS

- [ ] **Step 5: Commit Task 2**

```bash
git add src/meridian_x/classify.py src/meridian_x/core.py src/meridian_x/collect.py src/meridian_x/report.py src/meridian_x/sources/xxxclub.py src/meridian_x/sources/sukebei.py src/meridian_x/sources/torrentgalaxy.py tests/test_classify.py tests/test_sukebei.py
git commit -m "feat(classify): wire DB-backed actor, alias, and studio lookups across pipeline"
```

---

### Task 3: Add `meridian actor` and `meridian studio` CLI Subcommands

**Files:**
- Modify: `src/meridian_x/cli.py:210-320,460-531`
- Test: `tests/test_cli.py`

**Interfaces:**
- Consumes from Task 1: `MeridianDB` actor/studio methods
- Produces CLI commands:
  - `meridian actor list [--region JPN|WEST]`
  - `meridian actor add <name> --region JPN|WEST [--alias <alias> ...]`
  - `meridian actor rm <name> [--purge]`
  - `meridian studio list [--region JPN|WEST]`
  - `meridian studio add <name> --region JPN|WEST [--alias <alias> ...] [--replace-aliases]`
  - `meridian studio rm <name>`
- Produces helper functions in `src/meridian_x/cli.py`:
  - `run_actor_cli(argv: list[str], db_path: str | None = None) -> int`
  - `run_studio_cli(argv: list[str], db_path: str | None = None) -> int`

- [ ] **Step 1: Write failing CLI tests in `tests/test_cli.py`**

```python
def test_actor_cli_lifecycle_and_missing_region_error(tmp_path, capsys):
    from meridian_x.cli import run_actor_cli
    from meridian_x.db import MeridianDB

    db_path = str(tmp_path / "meridian.db")

    # Missing --region on brand-new actor returns non-zero cleanly
    rc = run_actor_cli(["add", "Kanna Seto"], db_path=db_path)
    assert rc == 2

    # Add with region + comma/repeated aliases
    assert run_actor_cli(
        ["add", "Kanna Seto", "--region", "JPN", "--alias", "瀬戸環奈,せとかんな"],
        db_path=db_path,
    ) == 0
    assert run_actor_cli(["list", "--region", "JPN"], db_path=db_path) == 0
    out = capsys.readouterr().out
    assert "Kanna Seto" in out
    assert "瀬戸環奈" in out

    # Remove (soft) vs purge
    assert run_actor_cli(["rm", "Kanna Seto"], db_path=db_path) == 0
    db = MeridianDB(db_path)
    assert db.get_favorite_actors() == []
    assert db.get_actress("Kanna Seto") is not None

    assert run_actor_cli(["rm", "Kanna Seto", "--purge"], db_path=db_path) == 0
    assert db.get_actress("Kanna Seto") is None


def test_studio_cli_lifecycle(tmp_path, capsys):
    from meridian_x.cli import run_studio_cli
    from meridian_x.db import MeridianDB

    db_path = str(tmp_path / "meridian.db")
    assert run_studio_cli(
        ["add", "Vixen", "--region", "WEST", "--alias", "vixen,tushy", "--alias", "slayed"],
        db_path=db_path,
    ) == 0
    assert run_studio_cli(["list", "--region", "WEST"], db_path=db_path) == 0
    assert "Vixen" in capsys.readouterr().out

    assert run_studio_cli(
        ["add", "Vixen", "--region", "WEST", "--alias", "vixen", "--replace-aliases"],
        db_path=db_path,
    ) == 0
    assert MeridianDB(db_path).get_studios("WEST") == {"Vixen": ["vixen"]}

    assert run_studio_cli(["rm", "Vixen"], db_path=db_path) == 0
    assert MeridianDB(db_path).get_studios() == {}
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `uv run pytest tests/test_cli.py -k "actor_cli or studio_cli" -v`
Expected: FAIL (`ImportError: cannot import name 'run_actor_cli'`)

- [ ] **Step 3: Implement `run_actor_cli`, `run_studio_cli`, and `main()` dispatch in `src/meridian_x/cli.py`**

- In `main()`, before flat `parser.parse_args()`, check `sys.argv[1:2]`: if `sys.argv[1] in ("actor", "studio")`, load optional `db_path` via `load_config()` (falling back to `None` if `settings.json` is absent) and exit with `sys.exit(run_actor_cli(sys.argv[2:], db_path=db_path))` (or `run_studio_cli`). Also include `"actor"` and `"studio"` in top-level `choices` / `--help` usage text so `meridian --help` documents both commands.
- Support both repeated `--alias foo --alias bar` and comma-separated `--alias "foo,bar"`.
- Catch `ValueError` (e.g. missing `--region` on unknown actor) and print a clear error message to `stderr`, returning exit code `2`.

- [ ] **Step 4: Run CLI tests to verify they pass**

Run: `uv run pytest tests/test_cli.py -v`
Expected: PASS

- [ ] **Step 5: Commit Task 3**

```bash
git add src/meridian_x/cli.py tests/test_cli.py
git commit -m "feat(cli): add meridian actor and studio management subcommands"
```

---

### Task 4: Migrate Live Data, Clean Config Files, Convert Settings-Coupled Tests, and Update Docs

**Files:**
- Modify: `config/settings.json` (gitignored local), `config/settings.json.example`, `config/settings.json.sops`
- Modify: `tests/test_classify.py:46-125`
- Modify: `.ai/RULES.md`, `docs/okf/reference/configuration.md`, `docs/okf/reference/cli-options.md`

**Interfaces:**
- Consumes from Tasks 1–3: `MeridianDB.migrate_classify_config`, DB-backed `classify` helpers, `meridian actor` / `meridian studio`

- [ ] **Step 1: Convert former `settings.json`-coupled tests in `tests/test_classify.py` to self-contained `tmp_path` DB fixtures**

Replace `load_config("config/settings.json")` / `load_config("config/settings.json.example")` in lines 46–125 (`test_dakota_doll_in_settings`, `test_exxxtrasmall_studio_classification`, `test_sinfulxxx_studio_classification`, `test_backdoorpov_studio_classification`, `test_slayed_maps_to_vixen_group`, `test_ultrafilms_maps_to_wowgirls_group`, `test_metart_network_consolidation`, `test_japanese_artists_classification`, `test_japanese_artists_favorite_list`) with a shared pytest fixture `seeded_db_config(tmp_path)` that seeds representative WEST/JPN actors, aliases, and studio networks via `MeridianDB.migrate_classify_config()`, plus a test asserting `config/settings.json.example` no longer contains `artists`, `artist_aliases`, or `studios`.

- [ ] **Step 2: Run `tests/test_classify.py` to see the `settings.json.example` cleanup assertion fail before cleaning config**

Run: `uv run pytest tests/test_classify.py -v`
Expected: FAIL on assertion that `artists` / `studios` / `artist_aliases` are absent from `config/settings.json.example`.

- [ ] **Step 3: Migrate live `config/settings.json` into `data/meridian.db`, clean config files, and re-encrypt `settings.json.sops`**

1. Run migration and verify counts match 100%:
   ```bash
   uv run python -c '
   import json
   from pathlib import Path
   from meridian_x.db import MeridianDB

   raw = json.loads(Path("config/settings.json").read_text(encoding="utf-8"))
   classify = raw.get("classify", {})
   expected_jpn = set(classify.get("artists", {}).get("JPN", []))
   expected_west = set(classify.get("artists", {}).get("WEST", []))
   expected_studios = set(classify.get("studios", {}).get("WEST", {})) | set(classify.get("studios", {}).get("JPN", {}))

   db = MeridianDB(raw.get("db_path") or "data/meridian.db")
   res = db.migrate_classify_config(classify)
   print("Migrated:", res)

   assert set(db.get_favorite_actors("JPN")) >= expected_jpn
   assert set(db.get_favorite_actors("WEST")) >= expected_west
   assert set(db.get_studios().keys()) >= expected_studios
   '
   ```
2. Remove `"artists"`, `"artist_aliases"`, and `"studios"` from `classify` in both `config/settings.json` and `config/settings.json.example`.
3. Re-encrypt `config/settings.json.sops`:
   ```bash
   sops --encrypt --input-type binary --output-type binary config/settings.json > config/settings.json.sops
   ```

- [ ] **Step 4: Update `.ai/RULES.md` and reference docs (`docs/okf/reference/configuration.md`, `docs/okf/reference/cli-options.md`)**

- Document in `.ai/RULES.md` (`Configuration` & `Key Patterns`) that favorite actors (`actresses.is_favorite` + `aliases`) and studios (`studios`) live in `data/meridian.db` and are managed via `meridian actor` / `meridian studio`, while `config/settings.json` holds static runtime/infrastructure config only.
- Update `docs/okf/reference/configuration.md` and `docs/okf/reference/cli-options.md` to reflect removed JSON keys and new `actor` / `studio` CLI commands.

- [ ] **Step 5: Run full test suite, CLI smoke check, and Bandit static analysis**

Run:
```bash
uv run pytest tests/ -v
uv run meridian actor list
uv run meridian studio list
uv run bandit -r src -ll
```
Expected: All pytest tests PASS, `meridian actor list` and `meridian studio list` display migrated JPN/WEST actors and studios, and `bandit` reports 0 medium/high issues.

- [ ] **Step 6: Commit Task 4**

```bash
git add config/settings.json.example config/settings.json.sops tests/test_classify.py .ai/RULES.md docs/okf/reference/configuration.md docs/okf/reference/cli-options.md
git commit -m "refactor(config): migrate actors and studios to meridian.db and update docs"
```
