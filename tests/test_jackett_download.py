import hashlib
from unittest.mock import MagicMock, patch

import pytest
import requests

from meridian_x.sources.jackett import parse_torznab, resolve, search

DETAILS = "https://xxxclub.to/torrents/details/~5069218059458507245"
DL_URL = "http://j:9117/dl/xxxclub/?jackett_apikey=SECRETKEY&path=abc"

HASHLESS_XML = f"""<?xml version="1.0" encoding="UTF-8"?>
<rss version="2.0" xmlns:torznab="http://torznab.com/schemas/2015/feed"><channel>
<item>
  <title>Tushy 26 11 29 Matty Mila Perez XXX 1080p MP4-NBQ [XC]</title>
  <guid>{DETAILS}</guid>
  <jackettindexer id="xxxclub">XXXClub</jackettindexer>
  <comments>{DETAILS}</comments>
  <size>7312181821</size>
  <link>http://j:9117/dl/xxxclub/?jackett_apikey=SECRETKEY&amp;path=abc</link>
  <enclosure url="http://j:9117/dl/xxxclub/?jackett_apikey=SECRETKEY&amp;path=abc" length="7312181821" type="application/x-bittorrent" />
  <torznab:attr name="seeders" value="131" />
  <torznab:attr name="peers" value="183" />
</item>
<item>
  <title>no guid no link</title>
  <jackettindexer id="foo">Foo</jackettindexer>
</item>
</channel></rss>"""

DL_ITEM = {"id": "xxxclub:~5069218059458507245", "indexer": "xxxclub", "download_url": DL_URL}


def test_parse_torznab_keeps_hashless_item_with_details_guid():
    items = parse_torznab(HASHLESS_XML)
    assert len(items) == 1
    item = items[0]
    assert item["id"] == "xxxclub:~5069218059458507245"
    assert item["magnet_url"] == ""
    assert item["download_url"] == DL_URL
    assert item["seeders"] == 131 and item["leechers"] == 183
    assert item["indexer"] == "xxxclub"


def test_parse_torznab_hashes_guid_without_details_slug():
    xml = HASHLESS_XML.replace(DETAILS, "https://example.org/release/42").replace('id="xxxclub"', 'id="foo"')
    items = parse_torznab(xml)
    assert len(items) == 1
    digest = hashlib.sha256(b"https://example.org/release/42").hexdigest()[:16]
    assert items[0]["id"] == f"foo:{digest}"


def test_parse_torznab_skips_item_without_guid_and_link():
    xml = HASHLESS_XML.replace(f"<guid>{DETAILS}</guid>", "")
    assert parse_torznab(xml) == []


def test_resolve_returns_magnet_from_redirect():
    resp = MagicMock(status_code=302, headers={"Location": "magnet:?xt=urn:btih:ABC"}, content=b"")
    with patch("requests.get") as mock_get:
        mock_get.return_value = resp
        payload = resolve(dict(DL_ITEM))
    assert payload == {"type": "magnet", "data": "magnet:?xt=urn:btih:ABC"}
    assert mock_get.call_args.kwargs["allow_redirects"] is False


def test_resolve_returns_torrent_bytes():
    torrent = b"d8:announce3:fooe"
    resp = MagicMock(status_code=200, headers={}, content=torrent)
    with patch("requests.get") as mock_get:
        mock_get.return_value = resp
        payload = resolve(dict(DL_ITEM))
    assert payload == {"type": "metainfo", "data": torrent}


def test_resolve_prefers_magnet_and_none_without_links():
    assert resolve({"magnet_url": "magnet:?xt=urn:btih:ABC"}) == {"type": "magnet", "data": "magnet:?xt=urn:btih:ABC"}
    assert resolve({"id": "x"}) is None


@pytest.mark.parametrize("failure", ["connection", "http500", "not_torrent"])
def test_resolve_failure_returns_none_without_leaking_api_key(caplog, failure):
    with caplog.at_level("ERROR"), patch("requests.get") as mock_get:
        if failure == "connection":
            mock_get.side_effect = requests.ConnectionError(f"boom {DL_URL}")
        elif failure == "http500":
            mock_get.return_value = MagicMock(status_code=500, headers={}, content=b"err")
        else:
            mock_get.return_value = MagicMock(status_code=200, headers={}, content=b"<html>")
        payload = resolve(dict(DL_ITEM))
    assert payload is None
    assert "SECRETKEY" not in caplog.text
    assert "jackett_apikey" not in caplog.text


def test_search_indexer_argument_overrides_config():
    cfg = {"sources": {"jackett": {"url": "http://j:9117", "api_key": "K", "indexer": "all"}}}
    with patch("requests.get") as mock_get:
        mock_get.return_value = MagicMock(text=HASHLESS_XML)
        search("tushy", config=cfg, indexer="xxxclub")
    assert "/indexers/xxxclub/results/torznab/api" in mock_get.call_args.args[0]


def test_resolve_does_not_log_api_key_at_debug_level(caplog):
    import http.server
    import logging
    import threading

    class Handler(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            self.send_response(302)
            self.send_header("Location", "magnet:?xt=urn:btih:ABC")
            self.end_headers()

        def log_message(self, *args):
            pass

    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        item = {
            "id": "xxxclub:~1",
            "indexer": "xxxclub",
            "download_url": f"http://127.0.0.1:{server.server_port}/dl/xxxclub/?jackett_apikey=SECRETKEY&path=abc",
        }
        with caplog.at_level(logging.DEBUG):
            payload = resolve(item)
    finally:
        server.shutdown()
        server.server_close()
    assert payload == {"type": "magnet", "data": "magnet:?xt=urn:btih:ABC"}
    assert "SECRETKEY" not in caplog.text
