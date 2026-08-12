"""SearXNG MCP Server — Web search via Model Context Protocol."""

import os
from typing import Any

import httpx
from mcp.server.fastmcp import FastMCP

# ---------------------------------------------------------------------------
# Configuration
# ---------------------------------------------------------------------------

DEFAULT_SEARXNG_URL = "https://search.sapti.me"  # public instance fallback
SEARXNG_URL_ENV = "SEARXNG_URL"
SEARXNG_ENGINES_ENV = "SEARXNG_ENGINES"       # comma-separated, e.g. google,bing,duckduckgo
SEARXNG_LANG_ENV = "SEARXNG_LANG"              # e.g. en-US, zh-TW


def _load_config() -> dict[str, Any]:
    """Load configuration from environment variables."""
    url = os.environ.get(SEARXNG_URL_ENV) or DEFAULT_SEARXNG_URL

    engines_str = os.environ.get(SEARXNG_ENGINES_ENV, "")
    engines = [e.strip() for e in engines_str.split(",") if e.strip()] if engines_str else []

    lang = os.environ.get(SEARXNG_LANG_ENV, "en-US")

    return {"url": url.rstrip("/"), "engines": engines or None, "lang": lang}


# ---------------------------------------------------------------------------
# SearXNG API client
# ---------------------------------------------------------------------------

class SearXNGClient:
    """Thin HTTP client for the SearXNG JSON API."""

    def __init__(self, base_url: str, engines: list[str] | None = None, language: str = "en-US"):
        self.base_url = base_url
        self.engines = engines
        self.language = language

    async def search(
        self,
        query: str,
        categories: list[str] | None = None,
        engines: list[str] | None = None,
        language: str | None = None,
        pageno: int = 1,
        time_range: str | None = None,
        max_results: int = 10,
    ) -> dict[str, Any]:
        """Execute a SearXNG search and return structured results."""
        params: dict[str, Any] = {
            "q": query,
            "format": "json",
            "pageno": pageno,
        }

        if categories:
            params["categories"] = ",".join(categories)
        if engines:
            params["engines"] = ",".join(engines)
        else:
            params["engines"] = ",".join(self.engines) if self.engines else None

        lang = language or self.language
        if lang:
            params["language"] = lang

        if time_range:
            params["time_range"] = time_range

        async with httpx.AsyncClient(timeout=30.0) as client:
            resp = await client.get(f"{self.base_url}/search", params=params)
            resp.raise_for_status()
            data = resp.json()

        results = []
        for item in (data.get("results") or [])[:max_results]:
            results.append({
                "title": item.get("title", ""),
                "url": item.get("url", ""),
                "engine": item.get("engine", ""),
                "content": item.get("content", ""),
                "score": item.get("score"),
            })

        return {
            "query": query,
            "number_of_results": data.get("number_of_results"),
            "results": results,
            "suggestions": [s.get("url", "") for s in (data.get("suggestions") or [])[:5]],
        }

    async def search_web(
        self, query: str, max_results: int = 10, time_range: str | None = None
    ) -> dict[str, Any]:
        """Convenience wrapper for web-only searches."""
        return await self.search(
            query=query,
            categories=["general"],
            max_results=max_results,
            time_range=time_range,
        )

    async def get_instances(self) -> list[dict[str, Any]]:
        """List public SearXNG instances via searxng.org API."""
        async with httpx.AsyncClient(timeout=15.0) as client:
            resp = await client.get(
                "https://searxng.org/api/v1/search-engines",
                params={"format": "json"},
            )
            resp.raise_for_status()
            return resp.json().get("engines", [])


# ---------------------------------------------------------------------------
# MCP Server
# ---------------------------------------------------------------------------

cfg = _load_config()
client = SearXNGClient(
    base_url=cfg["url"],
    engines=cfg["engines"],
    language=cfg["lang"],
)

mcp = FastMCP("searxng-mcp-server")


@mcp.tool()
async def search_web(
    query: str,
    max_results: int = 10,
    time_range: str | None = None,
) -> str:
    """Search the web using a SearXNG instance.

    Args:
        query: The search query string.
        max_results: Maximum number of results to return (default 10).
        time_range: Filter by time — 'day', 'week', 'month', 'year'.
    """
    data = await client.search_web(query=query, max_results=max_results, time_range=time_range)

    lines = [f"🔍 Query: {data['query']}"]
    if data.get("number_of_results"):
        lines.append(f"📊 Total results: {data['number_of_results']}")
    if data.get("suggestions"):
        lines.append(f"💡 Suggestions: {' | '.join(data['suggestions'])}")

    for i, r in enumerate(data["results"], 1):
        lines.append(f"\n{i}. **{r['title']}**")
        lines.append(f"   🔗 {r['url']}")
        if r.get("content"):
            lines.append(f"   📝 {r['content'][:200]}")

    return "\n".join(lines)


@mcp.tool()
async def search_specific(
    query: str,
    categories: list[str] = ["general"],
    engines: list[str] | None = None,
    max_results: int = 10,
    time_range: str | None = None,
) -> str:
    """Search using specific SearXNG categories and/or engines.

    Args:
        query: The search query string.
        categories: Comma-separated list of categories (general, images, videos, news, music, files, it, science, social media).
        engines: Optional comma-separated list of engine names to override defaults.
        max_results: Maximum number of results (default 10).
        time_range: Filter by time — 'day', 'week', 'month', 'year'.
    """
    cat_list = [c.strip() for c in categories] if isinstance(categories, str) else categories
    eng_list = [e.strip() for e in engines] if isinstance(engines, str) and engines else engines

    data = await client.search(
        query=query,
        categories=cat_list,
        engines=eng_list,
        max_results=max_results,
        time_range=time_range,
    )

    lines = [f"🔍 Query: {data['query']}"]
    if cat_list:
        lines.append(f"📁 Categories: {', '.join(cat_list)}")
    if eng_list:
        lines.append(f"⚙️  Engines: {', '.join(eng_list)}")

    for i, r in enumerate(data["results"], 1):
        lines.append(f"\n{i}. **{r['title']}**")
        lines.append(f"   🔗 {r['url']}")
        if r.get("content"):
            lines.append(f"   📝 {r['content'][:200]}")

    return "\n".join(lines)


@mcp.tool()
async def search_by_category(
    query: str,
    category: str = "general",
    max_results: int = 10,
) -> str:
    """Search a specific SearXNG category.

    Supported categories: general, images, videos, news, music, files, it, science, social media.

    Args:
        query: The search query string.
        category: Category to search (default 'general').
        max_results: Maximum number of results (default 10).
    """
    data = await client.search(
        query=query,
        categories=[category],
        max_results=max_results,
    )

    lines = [f"🔍 Query: {data['query']}"]
    lines.append(f"📁 Category: {category}")

    for i, r in enumerate(data["results"], 1):
        lines.append(f"\n{i}. **{r['title']}**")
        lines.append(f"   🔗 {r['url']}")
        if r.get("content"):
            lines.append(f"   📝 {r['content'][:200]}")

    return "\n".join(lines)


@mcp.tool()
async def list_engines() -> str:
    """List available SearXNG search engines from searxng.org."""
    try:
        engines = await client.get_instances()
        lines = [f"📋 Available SearXNG engines ({len(engines)} total):"]
        for eng in sorted(engines, key=lambda e: e.get("name", "")):
            name = eng.get("name", "unknown")
            cats = ", ".join(eng.get("categories", []))
            lines.append(f"  • {name} — categories: {cats}")
        return "\n".join(lines)
    except Exception as e:
        return f"⚠️ Failed to fetch engine list: {e}"


def main():
    """Entry point for the MCP server."""
    mcp.run(transport="stdio")


if __name__ == "__main__":
    main()
