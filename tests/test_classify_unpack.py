import subprocess
from unittest.mock import patch

from meridian_x.classify import _move_folder, _unpack_script

REMOTE = {"host": "h", "user": "u", "path": "/remote/complete"}


def _unpack(dest, src):
    p = subprocess.run(["bash", "-c", _unpack_script(), "_", str(dest), str(dest), str(src)],
                       capture_output=True, text=True)
    return p.returncode, p.stdout + p.stderr


def _make(files):
    for rel, content in files.items():
        p = rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(content)


def test_unpack_places_video_and_discards_sidecars(tmp_path):
    src, dest = tmp_path / "Release.XXX.1080p.MP4-WRB[XC]", tmp_path / "Vixen"
    _make({
        src / "scene.mp4": b"v" * 10,
        src / "scene.nfo": b"<movie/>",
        src / "scene-poster.jpg": b"jpg",
        src / "Torrent Downloaded From XXXClub.to .nfo": b"ad",
    })
    rc, out = _unpack(dest, src)
    assert rc == 0
    assert (dest / "scene.mp4").read_bytes() == b"v" * 10
    assert sorted(x.name for x in dest.iterdir()) == ["scene.mp4"]
    assert not src.exists()
    assert "UNPACK moved=1 dup=0 conflict=0" in out and "REMOVED" in out


def test_unpack_discards_folder_jpg(tmp_path):
    src, dest = tmp_path / "rel", tmp_path / "Wowgirls"
    _make({src / "a.mp4": b"v", src / "folder.jpg": b"jpg"})
    rc, out = _unpack(dest, src)
    assert rc == 0 and [x.name for x in dest.iterdir()] == ["a.mp4"] and not src.exists()


def test_unpack_removes_identical_duplicate_and_keeps_conflicting_file(tmp_path):
    dest = tmp_path / "Vixen"
    dup, conflict = tmp_path / "dup", tmp_path / "conflict"
    _make({dest / "same.mp4": b"same", dup / "same.mp4": b"same", conflict / "same.mp4": b"other"})
    rc, out = _unpack(dest, dup)
    assert rc == 0 and "DUP same.mp4" in out and not dup.exists() and (dest / "same.mp4").read_bytes() == b"same"
    rc, out = _unpack(dest, conflict)
    assert rc == 0 and "CONFLICT same.mp4" in out and "LEFTOVER 1" in out
    assert (conflict / "same.mp4").read_bytes() == b"other" and (dest / "same.mp4").read_bytes() == b"same"


def test_unpack_flattens_multipart_subfolders(tmp_path):
    src, dest = tmp_path / "set", tmp_path / "ALSScan"
    _make({src / "cd1" / "p1.mp4": b"1", src / "cd2" / "p2.mp4": b"2", src / "folder.jpg": b"jpg"})
    rc, out = _unpack(dest, src)
    assert rc == 0
    assert (dest / "p1.mp4").exists() and (dest / "p2.mp4").exists() and not src.exists()
    assert "UNPACK moved=2 dup=0 conflict=0" in out


def test_move_folder_routes_by_destination():
    calls = []

    def fake_ssh(remote, cmd):
        calls.append(cmd)
        return True, 'MOVED\nUNPACK moved=1 dup=0 conflict=0\nREMOVED\n'

    with patch("meridian_x.classify._ssh", fake_ssh):
        assert _move_folder(REMOTE, "rel", "Vixen", False) == "moved"
        assert _move_folder(REMOTE, "rel", "Actors/Kanna Seto", False) == "moved"
    assert "UNPACK" in calls[0] and 'mv "$3" "$2" && echo "MOVED"' not in calls[0]
    assert "UNPACK" not in calls[1] and 'mv "$3" "$2" && echo "MOVED"' in calls[1]


def test_move_folder_reports_partial_and_duplicate_only():
    outputs = iter([(True, "CONFLICT a.mp4\nLEFTOVER 1\nUNPACK moved=0 dup=0 conflict=1\n"),
                    (True, "DUP a.mp4\nREMOVED\nUNPACK moved=0 dup=1 conflict=0\n")])
    with patch("meridian_x.classify._ssh", lambda remote, cmd: next(outputs)):
        assert _move_folder(REMOTE, "rel", "West", False) == "partial"
        assert _move_folder(REMOTE, "rel", "West", False) == "skip_dup"
