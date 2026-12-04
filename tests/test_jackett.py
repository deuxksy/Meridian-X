from unittest.mock import MagicMock, patch

from meridian_x.cli import build_favorite_queries
from meridian_x.db import MeridianDB
from meridian_x.sources.jackett import parse_torznab, resolve, search

TORZNAB_XML = """<?xml version="1.0" encoding="UTF-8"?>
<rss version="2.0" xmlns:torznab="http://torznab.com/schemas/2015/feed"><channel>
<item>
  <title>Vixen 26 12 01 Jane Doe 1080p</title>
  <jackettindexer id="xxxclub">XXXClub</jackettindexer>
  <comments>https://xxxclub.to/torrents/details/1</comments>
  <size>4348654387</size>
  <torznab:attr name="infohash" value="ABCDEF1234567890ABCDEF1234567890ABCDEF12" />
  <torznab:attr name="magneturl" value="magnet:?xt=urn:btih:ABCDEF1234567890ABCDEF1234567890ABCDEF12" />
  <torznab:attr name="seeders" value="7" />
  <torznab:attr name="peers" value="9" />
</item>
<item><title>no hash</title></item>
</channel></rss>"""


def test_parse_torznab_maps_fields_and_skips_missing_hash():
    items = parse_torznab(TORZNAB_XML)
    assert len(items) == 1
    item = items[0]
    assert item["id"] == "jackett:abcdef1234567890abcdef1234567890abcdef12"
    assert item["title"] == "Vixen 26 12 01 Jane Doe 1080p"
    assert item["magnet_url"].startswith("magnet:?xt=urn:btih:")
    assert item["seeders"] == 7 and item["leechers"] == 9
    assert item["indexer"] == "xxxclub"
    assert resolve(item, {}) == {"type": "magnet", "data": item["magnet_url"]}


def test_search_requires_api_key():
    assert search("x", config={"sources": {"jackett": {}}}) == []


def test_search_calls_torznab_endpoint():
    cfg = {"sources": {"jackett": {"url": "http://j:9117/", "api_key": "K"}}}
    with patch("requests.get") as mock_get:
        mock_get.return_value = MagicMock(text=TORZNAB_XML)
        results = search("Vixen", config=cfg)
    assert len(results) == 1
    url = mock_get.call_args.args[0]
    assert url == "http://j:9117/api/v2.0/indexers/all/results/torznab/api"
    assert mock_get.call_args.kwargs["params"]["q"] == "Vixen"


def test_build_favorite_queries(tmp_path):
    db = MeridianDB(db_path=tmp_path / "t.db")
    db.add_favorite_actor("MINAMO", region="JPN", aliases=["みなも"])
    db.save_studio("Vixen", region="WEST", aliases=["tushy"])
    queries = dict(build_favorite_queries(db))
    assert queries["MINAMO"] == ["みなも"]
    assert "みなも" not in queries
    assert queries["Vixen"] == []


def test_run_search_favorites_fallback_to_alias(tmp_path, mocker):
    from meridian_x.cli import run_search_favorites

    db_path = tmp_path / "t.db"
    db = MeridianDB(db_path=db_path)
    db.add_favorite_actor("ActorA", region="JPN", aliases=["別名A"])
    db.add_favorite_actor("ActorB", region="JPN", aliases=["別名B"])

    mocker.patch("meridian_x.core.load_config", return_value={"db_path": str(db_path)})

    def fake_search(q, category="", config=None):
        if q == "ActorA":
            return [{"id": "jackett:aaa", "title": "ActorA 1080p", "magnet_url": "magnet:?xt=urn:btih:aaa", "seeders": 5}]
        if q == "ActorB":
            return []
        if q == "別名B":
            return [{"id": "jackett:bbb", "title": "別名B 1080p", "magnet_url": "magnet:?xt=urn:btih:bbb", "seeders": 3}]
        return []

    mock_src = MagicMock()
    mock_src.search.side_effect = fake_search
    mock_src.resolve.side_effect = lambda item, cfg: {"type": "magnet", "data": item["magnet_url"]}
    mocker.patch.dict("meridian_x.sources.SOURCES", {"jackett": mock_src})

    sent = run_search_favorites(source="jackett", delay=0, dry_run=True, max_downloads=10)
    assert sent == 2
    called_queries = [c.args[0] for c in mock_src.search.call_args_list]
    assert called_queries == ["ActorA", "ActorB", "別名B"]
