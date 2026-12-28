"""Thin Zhipu standalone web-search client (POST /api/paas/v4/web_search)."""
import sys

import requests


class ZhipuSearchClient:
    """Calls bigmodel's standalone search API. Returns [] on any failure so
    callers degrade gracefully instead of crashing the agent loop — but the
    failure is printed to stderr so transient outages stay diagnosable."""

    BASE_URL = "https://open.bigmodel.cn/api/paas/v4/web_search"

    def __init__(self, api_key: str, engine: str = "search_std"):
        self._api_key = api_key
        self._engine = engine

    def search(self, query: str, count: int = 5) -> list[dict]:
        try:
            resp = requests.post(
                self.BASE_URL,
                headers={
                    "Authorization": f"Bearer {self._api_key}",
                    "Content-Type": "application/json",
                },
                json={
                    "search_query": query,
                    "search_engine": self._engine,
                    "search_intent": False,
                    "count": count,
                },
                timeout=15,
            )
            resp.raise_for_status()
            data = resp.json()
            return data.get("search_result") or []
        except Exception as e:  # noqa: BLE001 - degrade, but stay visible
            print(f"[web_search] search failed for {query!r}: {e}",
                  file=sys.stderr)
            return []
