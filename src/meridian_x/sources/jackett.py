"""Jackett(Torznab) 검색 소스. 공개 인덱서 전체(all)를 하나의 API로 검색한다."""
import logging
import xml.etree.ElementTree as ET

import requests

logger = logging.getLogger(__name__)

TORZNAB_NS = "{http://torznab.com/schemas/2015/feed}"
DEFAULT_URL = "http://127.0.0.1:9117"
DEFAULT_INDEXER = "all"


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


def search(query: str, category: str = "", config: dict = None) -> list[dict]:
    """Jackett Torznab 키워드 검색. 실패 시 빈 리스트."""
    cfg = _settings(config)
    api_key = cfg.get("api_key")
    if not api_key:
        logger.error("jackett api_key not configured (sources.jackett.api_key)")
        return []

    base = cfg.get("url", DEFAULT_URL).rstrip("/")
    indexer = cfg.get("indexer", DEFAULT_INDEXER)
    params = {"apikey": api_key, "t": "search", "q": query}
    if category:
        params["cat"] = category

    try:
        response = requests.get(
            f"{base}/api/v2.0/indexers/{indexer}/results/torznab/api",
            params=params,
            timeout=cfg.get("request_timeout", 60),
        )
        response.raise_for_status()
    except Exception as e:
        logger.error(f"Jackett search failed for '{query}': {e}")
        return []

    return parse_torznab(response.text)


def resolve(item: dict, config: dict) -> dict | None:
    magnet_url = item.get("magnet_url")
    if not magnet_url:
        return None
    return {"type": "magnet", "data": magnet_url}
