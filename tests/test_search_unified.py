from unittest.mock import MagicMock, patch

import pytest

from meridian_x.cli import main, run_search
from meridian_x.core import format_size

FILTERS = {"exclude_extensions": [".txt"]}
TX_CONFIG = {"rpc_url": "http://tx/transmission/rpc", "filters": FILTERS, "download_dir": None}

GOOD = {
    "id": "jackett:aaa",
    "title": "Tushy 26 09 27 Nicole Kitt XXX 1080p MP4-NBQ [XC]",
    "magnet_url": "magnet:?xt=urn:btih:aaa",
    "size": "4502606434",
    "seeders": 81,
    "leechers": 94,
    "indexer": "xxxclub",
}
SD = {
    "id": "jackett:bbb",
    "title": "Back Shots Vol.6 (Tushy) 2026 WEB-DL 720p",
    "magnet_url": "magnet:?xt=urn:btih:bbb",
    "size": "3739094778",
    "seeders": 173,
    "leechers": 205,
}
DEAD = {
    "id": "jackett:ccc",
    "title": "Tushy - Mystica Jade 1080p",
    "magnet_url": "magnet:?xt=urn:btih:ccc",
    "size": "0",
    "seeders": 0,
    "leechers": 0,
}
TORRENT_ITEM = {
    "id": "xxxclub:~5069218059458507245",
    "title": "Tushy 26 11 29 Matty Mila Perez XXX 1080p MP4-NBQ [XC]",
    "download_url": "http://j/dl/xxxclub/?jackett_apikey=SECRETKEY",
    "size": "7312181821",
    "seeders": 131,
    "leechers": 183,
    "indexer": "xxxclub",
}


def test_format_size_converts_bytes_and_keeps_other_units():
    assert format_size("2529714183") == "2.36 GB"
    assert format_size(1536) == "1.50 KB"
    assert format_size("371") == "371 B"
    assert format_size("0") == "N/A"
    assert format_size("") == "N/A"
    assert format_size("2.0 GB") == "2.0 GB"


@pytest.fixture
def env(mocker):
    db = MagicMock()
    db.is_downloaded.return_value = False
    tx = MagicMock()
    tx.add_magnet.return_value = "aaa"
    tx.add_torrent.return_value = "bbb"
    mocker.patch("meridian_x.core.load_config", return_value={"transmission": TX_CONFIG})
    mocker.patch("meridian_x.db.MeridianDB", return_value=db)
    mocker.patch("meridian_x.transmission.TransmissionClient", return_value=tx)
    return db, tx


def test_run_search_filters_and_sends_with_magnet(env):
    db, tx = env
    with patch("meridian_x.sources.jackett.search", return_value=[SD, DEAD, GOOD]):
        count = run_search("tushy", auto=True, delay=0)
    assert count == 1
    tx.add_magnet.assert_called_once_with("magnet:?xt=urn:btih:aaa", download_dir=None, filters=FILTERS)
    tx.add_torrent.assert_not_called()
    db.add_download_history.assert_called_once_with(["jackett:aaa"], infohash="aaa")


def test_run_search_passes_indexer_to_jackett(env):
    with patch("meridian_x.sources.jackett.search", return_value=[]) as mock_search:
        assert run_search("tushy", indexer="xxxclub", dry_run=True) == 0
    assert mock_search.call_args.kwargs["indexer"] == "xxxclub"


def test_run_search_sends_torrent_bytes(env):
    db, tx = env
    with patch("meridian_x.sources.jackett.search", return_value=[TORRENT_ITEM]), \
         patch("meridian_x.sources.jackett.resolve", return_value={"type": "metainfo", "data": b"d8:announce3:fooe"}) as mock_resolve:
        count = run_search("tushy", auto=True, delay=0)
    assert count == 1
    mock_resolve.assert_called_once_with(TORRENT_ITEM, {"transmission": TX_CONFIG})
    tx.add_torrent.assert_called_once_with(b"d8:announce3:fooe", download_dir=None, filters=FILTERS)
    db.add_download_history.assert_called_once_with(["xxxclub:~5069218059458507245"], infohash="bbb")


def test_run_search_skips_history_when_rpc_fails(env):
    db, tx = env
    tx.add_magnet.return_value = None
    with patch("meridian_x.sources.jackett.search", return_value=[GOOD]):
        count = run_search("tushy", auto=True, delay=0)
    assert count == 0
    db.add_download_history.assert_not_called()


def test_run_search_marks_downloaded_items_and_skips(env, capsys):
    db, tx = env
    db.is_downloaded.return_value = True
    with patch("meridian_x.sources.jackett.search", return_value=[GOOD]), patch("builtins.input", return_value="1"):
        count = run_search("tushy")
    assert count == 0
    tx.add_magnet.assert_not_called()
    out = capsys.readouterr().out
    assert "[Downloaded] [xxxclub]" in out
    assert "4.19 GB" in out


def test_search_command_rejects_source_option():
    with patch("sys.argv", ["meridian", "search", "tushy", "--source", "sukebei"]):
        with pytest.raises(SystemExit) as exc_info:
            main()
    assert exc_info.value.code == 2


def test_search_command_passes_indexer(mocker):
    mock_run = mocker.patch("meridian_x.cli.run_search")
    with patch("sys.argv", ["meridian", "search", "tushy", "--indexer", "xxxclub", "--dry-run"]):
        main()
    assert mock_run.call_args.kwargs["indexer"] == "xxxclub"
