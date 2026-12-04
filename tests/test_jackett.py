from unittest.mock import MagicMock, patch

import pytest
import requests

from meridian_x.cli import build_favorite_queries
from meridian_x.db import MeridianDB
from meridian_x.sources.jackett import parse_torznab, reset_failover_state, resolve, search


@pytest.fixture(autouse=True)
def _reset_jackett_state(monkeypatch):
    monkeypatch.delenv("JACKETT_URL", raising=False)
    reset_failover_state()
    yield
    reset_failover_state()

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


def _ok_resp(text: str = TORZNAB_XML, status_code: int = 200):
    resp = MagicMock(status_code=status_code, text=text)
    resp.raise_for_status.return_value = None
    return resp


def _http_err_resp(status_code: int, url: str):
    resp = MagicMock(status_code=status_code)
    err = requests.HTTPError(f"{status_code} Error for url: {url}", response=resp)
    resp.raise_for_status.side_effect = err
    return resp


def test_search_probes_primary_once_and_caches_healthy():
    cfg = {
        "sources": {
            "jackett": {
                "url": "http://brla:9117/",
                "fallback_url": "http://127.0.0.1:9117",
                "api_key": "K",
                "probe_timeout": 2.5,
            }
        }
    }
    with patch("requests.get") as mock_get:
        mock_get.side_effect = [_ok_resp('{"status":"OK"}'), _ok_resp(), _ok_resp()]
        r1 = search("Q1", config=cfg)
        r2 = search("Q2", config=cfg)

    assert len(r1) == 1 and len(r2) == 1
    assert mock_get.call_count == 3
    assert mock_get.call_args_list[0].args[0] == "http://brla:9117/health"
    assert mock_get.call_args_list[0].kwargs["timeout"] == 2.5
    assert mock_get.call_args_list[1].args[0].startswith("http://brla:9117/api/v2.0/")
    assert mock_get.call_args_list[2].args[0].startswith("http://brla:9117/api/v2.0/")


def test_search_falls_back_sticky_when_health_fails():
    cfg = {
        "sources": {
            "jackett": {
                "url": "http://brla:9117",
                "fallback_url": "http://127.0.0.1:9117",
                "api_key": "K",
            }
        }
    }
    with patch("requests.get") as mock_get:
        mock_get.side_effect = [requests.ConnectionError("tailnet down"), _ok_resp(), _ok_resp()]
        r1 = search("Q1", config=cfg)
        r2 = search("Q2", config=cfg)

    assert len(r1) == 1 and len(r2) == 1
    assert mock_get.call_count == 3
    assert mock_get.call_args_list[0].args[0] == "http://brla:9117/health"
    assert mock_get.call_args_list[1].args[0].startswith("http://127.0.0.1:9117/api/v2.0/")
    assert mock_get.call_args_list[2].args[0].startswith("http://127.0.0.1:9117/api/v2.0/")


def test_search_falls_back_on_runtime_5xx_or_connection_error():
    cfg = {
        "sources": {
            "jackett": {
                "url": "http://brla:9117",
                "fallback_url": "http://127.0.0.1:9117",
                "api_key": "K",
            }
        }
    }
    err_503 = _http_err_resp(503, "http://brla:9117/api/v2.0/indexers/all/results/torznab/api?apikey=K")
    with patch("requests.get") as mock_get:
        mock_get.side_effect = [_ok_resp('{"status":"OK"}'), err_503, _ok_resp(), _ok_resp()]
        r1 = search("Q1", config=cfg)
        r2 = search("Q2", config=cfg)

    assert len(r1) == 1 and len(r2) == 1
    assert mock_get.call_count == 4
    assert mock_get.call_args_list[1].args[0].startswith("http://brla:9117/api/v2.0/")
    assert mock_get.call_args_list[2].args[0].startswith("http://127.0.0.1:9117/api/v2.0/")
    assert mock_get.call_args_list[3].args[0].startswith("http://127.0.0.1:9117/api/v2.0/")


def test_search_does_not_fallback_on_401_and_redacts_api_key(caplog):
    secret_key = "SUPER_SECRET_KEY_12345"
    cfg = {
        "sources": {
            "jackett": {
                "url": "http://brla:9117",
                "fallback_url": "http://127.0.0.1:9117",
                "api_key": secret_key,
            }
        }
    }
    err_401 = _http_err_resp(
        401,
        f"http://brla:9117/api/v2.0/indexers/all/results/torznab/api?apikey={secret_key}&q=test",
    )
    with patch("requests.get") as mock_get, caplog.at_level("WARNING"):
        mock_get.side_effect = [_ok_resp('{"status":"OK"}'), err_401]
        results = search("Q1", config=cfg)

    assert results == []
    assert mock_get.call_count == 2
    assert secret_key not in caplog.text


def test_search_uses_fallback_api_key_when_configured():
    cfg_sep = {
        "sources": {
            "jackett": {
                "url": "http://brla:9117",
                "fallback_url": "http://127.0.0.1:9117",
                "api_key": "PRIMARY_KEY",
                "fallback_api_key": "LOCAL_KEY",
            }
        }
    }
    with patch("requests.get") as mock_get:
        mock_get.side_effect = [_ok_resp("bad", status_code=503), _ok_resp()]
        results = search("Q1", config=cfg_sep)

    assert len(results) == 1
    assert mock_get.call_args_list[1].kwargs["params"]["apikey"] == "LOCAL_KEY"

    reset_failover_state()
    cfg_shared = {
        "sources": {
            "jackett": {
                "url": "http://brla:9117",
                "fallback_url": "http://127.0.0.1:9117",
                "api_key": "SHARED_KEY",
            }
        }
    }
    with patch("requests.get") as mock_get:
        mock_get.side_effect = [requests.Timeout("timeout"), _ok_resp()]
        results = search("Q1", config=cfg_shared)

    assert len(results) == 1
    assert mock_get.call_args_list[1].kwargs["params"]["apikey"] == "SHARED_KEY"


def test_search_env_override_disables_fallback(monkeypatch):
    monkeypatch.setenv("JACKETT_URL", "http://127.0.0.1:9117/")
    cfg = {
        "sources": {
            "jackett": {
                "url": "http://brla:9117",
                "fallback_url": "http://other:9117",
                "api_key": "K",
            }
        }
    }
    with patch("requests.get") as mock_get:
        mock_get.side_effect = requests.ConnectionError("local down")
        results = search("Q1", config=cfg)

    assert results == []
    assert mock_get.call_count == 1
    assert mock_get.call_args.args[0] == "http://127.0.0.1:9117/api/v2.0/indexers/all/results/torznab/api"


def test_search_env_override_uses_fallback_api_key_when_matching_fallback_url(monkeypatch):
    monkeypatch.setenv("JACKETT_URL", "http://127.0.0.1:9117/")
    cfg = {
        "sources": {
            "jackett": {
                "url": "http://brla:9117",
                "fallback_url": "http://127.0.0.1:9117",
                "api_key": "PRIMARY_KEY",
                "fallback_api_key": "LOCAL_KEY",
            }
        }
    }
    with patch("requests.get") as mock_get:
        mock_get.return_value = _ok_resp()
        results = search("Q1", config=cfg)

    assert len(results) == 1
    assert mock_get.call_count == 1
    assert mock_get.call_args.kwargs["params"]["apikey"] == "LOCAL_KEY"


def test_search_skips_probe_when_fallback_same_as_primary():
    cfg = {
        "sources": {
            "jackett": {
                "url": "http://127.0.0.1:9117/",
                "fallback_url": "http://127.0.0.1:9117",
                "api_key": "K",
            }
        }
    }
    with patch("requests.get") as mock_get:
        mock_get.return_value = _ok_resp()
        results = search("Q1", config=cfg)

    assert len(results) == 1
    assert mock_get.call_count == 1
    assert mock_get.call_args.args[0] == "http://127.0.0.1:9117/api/v2.0/indexers/all/results/torznab/api"
