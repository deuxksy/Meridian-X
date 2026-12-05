import sqlite3

from meridian_x.db import MeridianDB


def test_history_marks_pruned_and_skips_marked_rows(tmp_path):
    db = MeridianDB(db_path=tmp_path / "t.db")
    db.add_download_history(["jackett:abc"], infohash="abc")
    db.add_download_history(["xxxclub:~1"], infohash="def")
    db.add_download_history(["onejav:START-001"])
    assert db.is_downloaded("jackett:abc")
    assert db.get_download_history() == {"jackett:abc", "xxxclub:~1", "onejav:START-001"}

    assert db.mark_pruned_by_infohash("abc") == 1
    assert db.mark_pruned_by_infohash("def") == 1
    assert db.mark_pruned_by_infohash("zzz") == 0
    assert not db.is_downloaded("jackett:abc")
    assert db.get_download_history() == {"onejav:START-001"}

    db.add_download_history(["jackett:abc"])
    assert db.is_downloaded("jackett:abc")


def test_mark_pruned_links_legacy_jackett_id_without_infohash(tmp_path):
    db = MeridianDB(db_path=tmp_path / "t.db")
    db.add_download_history(["jackett:fff"])
    assert db.mark_pruned_by_infohash("fff") == 1
    assert not db.is_downloaded("jackett:fff")


def test_migration_adds_columns_to_existing_history(tmp_path):
    path = tmp_path / "old.db"
    con = sqlite3.connect(path)
    con.execute(
        "CREATE TABLE download_history (id TEXT PRIMARY KEY, source TEXT NOT NULL, "
        "downloaded_at DATETIME DEFAULT CURRENT_TIMESTAMP)"
    )
    con.execute("INSERT INTO download_history (id, source) VALUES ('onejav:X-1', 'onejav')")
    con.commit()
    con.close()

    db = MeridianDB(db_path=path)
    assert db.get_download_history() == {"onejav:X-1"}
    db.add_download_history(["jackett:abc"], infohash="abc")
    assert db.mark_pruned_by_infohash("abc") == 1


def test_torrent_snapshots_roundtrip(tmp_path):
    db = MeridianDB(db_path=tmp_path / "t.db")
    db.upsert_torrent_snapshots([("abc", 1000, 10, "2026-12-04T00:00:00+00:00")])
    assert db.get_torrent_snapshots() == {"abc": (1000, 10, "2026-12-04T00:00:00+00:00")}
    db.upsert_torrent_snapshots([("abc", 1000, 50, "2026-12-05T00:00:00+00:00")])
    assert db.get_torrent_snapshots()["abc"] == (1000, 50, "2026-12-05T00:00:00+00:00")
    db.delete_torrent_snapshots(["abc"])
    assert db.get_torrent_snapshots() == {}


def test_legacy_history_migration_does_not_clear_pruned_mark(tmp_path):
    db = MeridianDB(db_path=tmp_path / "t.db")
    db.add_download_history(["jackett:abc"])
    assert db.mark_pruned_by_infohash("abc") == 1
    legacy = tmp_path / "downloads.txt"
    legacy.write_text("jackett:abc\n", encoding="utf-8")
    db.migrate_history_txt(str(legacy))
    assert not db.is_downloaded("jackett:abc")
