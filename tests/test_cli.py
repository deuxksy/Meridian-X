"""
cli.py 인자 파싱 회귀 테스트
"""
from unittest.mock import patch

import pytest

from meridian_x.cli import main


def test_favorite_flag_removed(capsys, mocker):
    mocker.patch("meridian_x.collect.run_transmission")
    with patch("sys.argv", ["meridian", "transmission", "--source", "onejav", "--favorite", "https://onejav.com/x"]):
        with pytest.raises(SystemExit) as e:
            main()
        assert e.value.code == 2
        assert "unrecognized arguments" in capsys.readouterr().err


def test_favorite_command_dispatches_run_favorite(mocker):
    rf = mocker.patch("meridian_x.collect.run_favorite")
    with patch("sys.argv", ["meridian", "favorite", "--dry-run"]):
        main()
    rf.assert_called_once()
    assert rf.call_args.kwargs.get("dry_run") is True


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


def test_studio_cli_lifecycle(tmp_path, capsys, mocker):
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

    # main() dispatches meridian actor list cleanly
    mocker.patch("meridian_x.cli.load_config", return_value={"db_path": db_path})
    with patch("sys.argv", ["meridian", "actor", "list"]):
        with pytest.raises(SystemExit) as exc:
            main()
        assert exc.value.code == 0



from meridian_x.cli import parse_selection_indices


def test_parse_selection_indices():

    assert parse_selection_indices("all", 5) == [1, 2, 3, 4, 5]
    assert parse_selection_indices("1,3-5", 5) == [1, 3, 4, 5]
    assert parse_selection_indices(" 2 , 4 ", 5) == [2, 4]
    assert parse_selection_indices("10, -1, 0", 5) == []
