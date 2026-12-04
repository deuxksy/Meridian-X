"""Jackett(Torznab) 검색 소스. 공개 인덱서 전체(all)를 하나의 API로 검색한다."""
import logging
import os
import xml.etree.ElementTree as ET

import requests

logger = logging.getLogger(__name__)

TORZNAB_NS = "{http://torznab.com/schemas/2015/feed}"
DEFAULT_URL = "http://127.0.0.1:9117"
DEFAULT_INDEXER = "all"
DEFAULT_PROBE_TIMEOUT = 3.0

_endpoint_state: dict[tuple[str, str], str] = {}


def reset_failover_state() -> None:
    _endpoint_state.clear()


def _settings(config: dict | None) -> dict:
    config = config or {}
    src = config.get("sources", {}).get("jackett") if isinstance(config.get("sources"), dict) else None
    return src if isinstance(src, dict) else config


def parse_torznab(xml_text: str) -> list[dict]:
    """Torznab RSS XML을 기존 item 형식으로 변환. infohash 없는 항목은 건너뛴다."""
    try:
        root = ET.fromstring(xml_text)
    except ET.ParseError as e:
        logger.error(f"Jackett response parse failed: {e}")
        return []

    items = []
    for node in root.iter("item"):
        attrs = {a.get("name"): a.get("value") for a in node.findall(f"{TORZNAB_NS}attr")}
        infohash = (attrs.get("infohash") or "").lower()
        magnet = attrs.get("magneturl")
        if not infohash or not magnet:
            continue
        indexer_node = node.find("jackettindexer")
        indexer = indexer_node.get("id", "") if indexer_node is not None else ""
        items.append({
            "id": f"jackett:{infohash}",
            "title": (node.findtext("title") or "").strip(),
            "magnet_url": magnet,
            "details_url": node.findtext("comments") or "",
            "size": node.findtext("size") or "",
            "seeders": int(attrs.get("seeders") or 0),
            "leechers": int(attrs.get("peers") or 0),
            "indexer": indexer,
            "description": "",
        })
    return items


def _probe_health(base_url: str, timeout: float) -> bool:
    try:
        resp = requests.get(f"{base_url}/health", timeout=timeout)
        return resp.status_code == 200
    except requests.RequestException:
        return False


def _is_failover_error(exc: Exception) -> bool:
    if isinstance(exc, (requests.ConnectionError, requests.Timeout)):
        return True
    if isinstance(exc, requests.HTTPError) and exc.response is not None:
        return exc.response.status_code >= 500
    return False


def _error_summary(exc: Exception) -> str:
    if isinstance(exc, requests.HTTPError) and exc.response is not None:
        return f"HTTP {exc.response.status_code}"
    return type(exc).__name__


def _fetch_torznab(
    base_url: str,
    api_key: str,
    indexer: str,
    query: str,
    category: str,
    timeout: tuple[float, float],
) -> str:
    params = {"apikey": api_key, "t": "search", "q": query}
    if category:
        params["cat"] = category
    response = requests.get(
        f"{base_url}/api/v2.0/indexers/{indexer}/results/torznab/api",
        params=params,
        timeout=timeout,
    )
    response.raise_for_status()
    return response.text


def search(query: str, category: str = "", config: dict | None = None) -> list[dict]:
    """Jackett Torznab 키워드 검색. primary 장애 시 fallback_url로 sticky 전환한다."""
    cfg = _settings(config)
    api_key = cfg.get("api_key")
    if not api_key:
        logger.error("jackett api_key not configured (sources.jackett.api_key)")
        return []

    indexer = cfg.get("indexer", DEFAULT_INDEXER)
    probe_timeout = float(cfg.get("probe_timeout", DEFAULT_PROBE_TIMEOUT))
    read_timeout = float(cfg.get("request_timeout", 60))
    timeout = (probe_timeout, read_timeout)

    primary = cfg.get("url", DEFAULT_URL).rstrip("/")
    fallback = (cfg.get("fallback_url") or "").strip().rstrip("/")
    fallback_key = cfg.get("fallback_api_key") or api_key

    env_url = os.environ.get("JACKETT_URL", "").strip().rstrip("/")
    if env_url:
        env_key = fallback_key if fallback and env_url == fallback else api_key
        try:
            xml_text = _fetch_torznab(env_url, env_key, indexer, query, category, timeout)
            return parse_torznab(xml_text)
        except Exception as e:
            logger.error(f"Jackett search failed ({env_url}) for '{query}': {_error_summary(e)}")
            return []

    if not fallback or fallback == primary:
        try:
            xml_text = _fetch_torznab(primary, api_key, indexer, query, category, timeout)
            return parse_torznab(xml_text)
        except Exception as e:
            logger.error(f"Jackett search failed ({primary}) for '{query}': {_error_summary(e)}")
            return []

    state_key = (primary, fallback)
    state = _endpoint_state.get(state_key)
    if state is None:
        if _probe_health(primary, probe_timeout):
            state = "primary"
        else:
            logger.warning(f"Jackett primary unhealthy ({primary}), falling back to {fallback}")
            state = "fallback"
        _endpoint_state[state_key] = state

    if state == "fallback":
        try:
            xml_text = _fetch_torznab(fallback, fallback_key, indexer, query, category, timeout)
            return parse_torznab(xml_text)
        except Exception as e:
            logger.error(f"Jackett fallback failed ({fallback}) for '{query}': {_error_summary(e)}")
            return []

    try:
        xml_text = _fetch_torznab(primary, api_key, indexer, query, category, timeout)
        return parse_torznab(xml_text)
    except Exception as e:
        if not _is_failover_error(e):
            logger.error(f"Jackett search failed ({primary}) for '{query}': {_error_summary(e)}")
            return []
        logger.warning(f"Jackett primary error ({primary}, {_error_summary(e)}), switching to {fallback}")
        _endpoint_state[state_key] = "fallback"
        try:
            xml_text = _fetch_torznab(fallback, fallback_key, indexer, query, category, timeout)
            return parse_torznab(xml_text)
        except Exception as fe:
            logger.error(f"Jackett fallback failed ({fallback}) for '{query}': {_error_summary(fe)}")
            return []


def resolve(item: dict, config: dict) -> dict | None:
    magnet_url = item.get("magnet_url")
    if not magnet_url:
        return None
    return {"type": "magnet", "data": magnet_url}
