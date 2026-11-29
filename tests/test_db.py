import sqlite3
from pathlib import Path
from meridian_x.db import MeridianDB

def test_db_init_creates_tables(tmp_path: Path):
    db_file = tmp_path / "test_meridian.db"
    db = MeridianDB(db_path=db_file)
    
    conn = sqlite3.connect(db_file)
    cursor = conn.cursor()
    cursor.execute("SELECT name FROM sqlite_master WHERE type='table';")
    tables = {row[0] for row in cursor.fetchall()}
    conn.close()

    assert "download_history" in tables
    assert "jav_metadata" in tables
    assert "west_metadata" in tables


def test_download_history_crud(tmp_path: Path):
    db = MeridianDB(db_path=tmp_path / "test.db")

    assert db.get_download_history() == set()
    assert not db.is_downloaded("onejav:SNOS125")

    db.add_download_history(["onejav:SNOS125", "xxxclub:abc12345"])
    assert db.is_downloaded("onejav:SNOS125")
    assert db.is_downloaded("SNOS125")  # test prefix fallback
    assert db.get_download_history() == {"onejav:SNOS125", "xxxclub:abc12345"}


def test_migrate_history_txt(tmp_path: Path):
    db = MeridianDB(db_path=tmp_path / "test.db")
    txt_file = tmp_path / "downloaded_history.txt"
    txt_file.write_text("SNOS100\nonejav:SNOS101\nxxxclub:HASH99\n", encoding="utf-8")

    migrated_count = db.migrate_history_txt(str(txt_file))
    assert migrated_count == 3
    history = db.get_download_history()
    assert "onejav:SNOS100" in history
    assert "onejav:SNOS101" in history
    assert "xxxclub:HASH99" in history

    bak_file = tmp_path / "downloaded_history.txt.bak"
    assert not txt_file.exists()
    assert bak_file.exists()


def test_jav_metadata_crud(tmp_path: Path):
    db = MeridianDB(db_path=tmp_path / "test.db")
    meta = {
        "code": "SNOS-125",
        "title": "Test Title",
        "makers": ["S1"],
        "actresses": ["Actress A"],
        "genres": ["Genre B"],
        "cover_url": "http://example.com/cover.jpg",
        "source": "web_db",
    }
    assert db.get_jav_metadata("SNOS-125") is None
    db.save_jav_metadata("SNOS-125", meta)
    res = db.get_jav_metadata("SNOS-125")
    assert res is not None
    assert res["code"] == "SNOS-125"
    assert res["actresses"] == ["Actress A"]


def test_west_metadata_crud(tmp_path: Path):
    db = MeridianDB(db_path=tmp_path / "test.db")
    meta = {
        "query_term": "vixen test",
        "title": "West Scene",
        "studio": "Vixen",
        "performers": ["Performer X"],
        "tags": ["VR"],
        "date": "2026-01-01",
        "source": "stashdb",
    }
    assert db.get_west_metadata("vixen test") is None
    db.save_west_metadata("vixen test", meta)
    res = db.get_west_metadata("vixen test")
    assert res is not None
    assert res["studio"] == "Vixen"
    assert res["performers"] == ["Performer X"]


def test_actresses_crud(tmp_path: Path):
    db = MeridianDB(db_path=tmp_path / "test.db")
    profile = {
        "name": "테스트배우",
        "name_en": "Test Actress",
        "region": "JPN",
        "birthday": "2000-01-01",
        "height_cm": 150,
        "measurements": "B82(D)/W56/H84",
        "debut": "2020-01",
        "debut_work": "TEST-001 테스트 데뷔작",
        "label": "테스트레이블",
        "agency": "테스트소속사",
        "concept": "테스트 컨셉",
        "aliases": ["別名テスト"],
        "source_url": "https://example.com/test",
    }
    assert db.get_actress("테스트배우") is None
    db.save_actress(profile)
    res = db.get_actress("테스트배우")
    assert res is not None
    assert res["region"] == "JPN"
    assert res["name_en"] == "Test Actress"
    assert res["height_cm"] == 150
    assert res["aliases"] == ["別名テスト"]

    all_jpn = db.get_all_actresses(region="JPN")
    assert len(all_jpn) == 1 and all_jpn[0]["name"] == "테스트배우"
    assert db.get_all_actresses(region="WEST") == []

    profile["concept"] = "갱신된 컨셉"
    db.save_actress(profile)
    updated = db.get_actress("테스트배우")
    assert updated is not None
    assert updated["concept"] == "갱신된 컨셉"


def test_migrate_json_caches(tmp_path: Path):
    import json
    db = MeridianDB(db_path=tmp_path / "test.db")
    jav_file = tmp_path / "jav_cache.json"
    west_file = tmp_path / "west_cache.json"

    jav_file.write_text(
        json.dumps({
            "SNOS-125": {"code": "SNOS-125", "title": "Legacy JAV", "actresses": ["Act A"]}
        }),
        encoding="utf-8",
    )

    west_file.write_text(
        json.dumps({
            "vixen scene": {"query_term": "vixen scene", "title": "Legacy West", "studio": "Vixen"}
        }),
        encoding="utf-8",
    )

    res = db.migrate_json_caches(jav_json=str(jav_file), west_json=str(west_file))
    assert res == {"jav_migrated": 1, "west_migrated": 1}

    jav_res = db.get_jav_metadata("SNOS-125")
    assert jav_res is not None
    assert jav_res["title"] == "Legacy JAV"

    west_res = db.get_west_metadata("vixen scene")
    assert west_res is not None
    assert west_res["title"] == "Legacy West"

    jav_bak_file = tmp_path / "jav_cache.json.bak"
    west_bak_file = tmp_path / "west_cache.json.bak"
    assert not jav_file.exists()
    assert jav_bak_file.exists()
    assert not west_file.exists()
    assert west_bak_file.exists()


def test_retention_stats_roundtrip(tmp_path: Path):
    db = MeridianDB(db_path=tmp_path / "test.db")
    assert db.get_retention_stats() == {"actor": {}, "studio": {}, "prefix": {}}
    db.save_retention_stats({"Kubera Fortuna": 26}, {"Wowgirls": 58, "FC2": 62}, {"START": 5})
    assert db.get_retention_stats() == {
        "actor": {"Kubera Fortuna": 26},
        "studio": {"Wowgirls": 58, "FC2": 62},
        "prefix": {"START": 5},
    }
    db.save_retention_stats({"MINAMO": 8}, {"FC2": 63})
    assert db.get_retention_stats() == {
        "actor": {"MINAMO": 8},
        "studio": {"FC2": 63},
        "prefix": {},
    }


def test_favorite_actors_crud_and_profile_preservation(tmp_path):
    db = MeridianDB(tmp_path / "meridian.db")
    db.save_actress({
        "name": "Rena Miyashita",
        "region": "JPN",
        "birthday": "2002-07-15",
        "aliases": ["宮下玲奈"],
    })
    assert db.get_favorite_actors() == []

    rec = db.add_favorite_actor("rena miyashita", aliases=[" 宮下玲奈 ", "", "れな"])
    assert rec["name"] == "Rena Miyashita"
    assert rec["is_favorite"] is True
    assert rec["birthday"] == "2002-07-15"
    assert rec["aliases"] == ["宮下玲奈", "れな"]

    db.save_actress({
        "name": "Rena Miyashita",
        "region": "JPN",
        "birthday": "2002-07-15",
        "aliases": ["宮下玲奈", "れな"],
    })
    assert db.get_favorite_actors("JPN") == ["Rena Miyashita"]
    assert db.get_favorite_actor_aliases("JPN") == {"Rena Miyashita": ["宮下玲奈", "れな"]}
    details = db.list_favorite_actors_detail("JPN")
    assert len(details) == 1 and details[0]["name"] == "Rena Miyashita"

    assert db.remove_favorite_actor("RENA MIYASHITA", purge=False) is True
    assert db.get_favorite_actors() == []
    assert db.get_actress("Rena Miyashita")["birthday"] == "2002-07-15"

    assert db.remove_favorite_actor("Rena Miyashita", purge=True) is True
    assert db.get_actress("Rena Miyashita") is None


def test_add_new_favorite_actor_requires_region(tmp_path):
    import pytest

    db = MeridianDB(tmp_path / "meridian.db")
    with pytest.raises(ValueError, match="region"):
        db.add_favorite_actor("New Actor")


def test_studios_crud_and_case_matching(tmp_path):
    db = MeridianDB(tmp_path / "meridian.db")
    db.save_studio("Vixen", "west", aliases=["vixen", "tushy"])
    db.save_studio("vixen", "WEST", aliases=["slayed", " tushy ", ""], merge_aliases=True)
    assert db.get_studios("WEST") == {"Vixen": ["vixen", "tushy", "slayed"]}
    details = db.list_studios_detail("WEST")
    assert details == [{"name": "Vixen", "region": "WEST", "aliases": ["vixen", "tushy", "slayed"]}]

    db.save_studio("Vixen", "WEST", aliases=["vixen"], merge_aliases=False)
    assert db.get_studios("WEST") == {"Vixen": ["vixen"]}

    assert db.remove_studio("VIXEN") is True
    assert db.get_studios() == {}


def test_migrate_classify_config_idempotent(tmp_path):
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


def test_clean_aliases_bare_string_and_whitespace_region(tmp_path):
    db = MeridianDB(tmp_path / "meridian.db")
    rec = db.add_favorite_actor("Kanna Seto", region="JPN", aliases="瀬戸環奈")  # type: ignore[arg-type]
    assert rec["aliases"] == ["瀬戸環奈"]

    updated = db.add_favorite_actor("Kanna Seto", region="   ", aliases=["せとかんな"])
    assert updated["region"] == "JPN"
    assert updated["aliases"] == ["瀬戸環奈", "せとかんな"]




