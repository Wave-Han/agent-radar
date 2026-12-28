"""web_search tool: real-time web search via bigmodel's standalone search API.

Registered as a regular function tool so it flows through the ReAct loop,
per-expert tool subsets, and any chat model (GLM or DeepSeek fallback) —
unlike the chat-completions web_search plugin, which the glm-5.x server
silently drops when function tools are mixed in (verified by live probe).
"""

SPEC = {
    "type": "function",
    "function": {
        "name": "web_search",
        "description": (
            "Search the web for real-time information (news, funding, "
            "releases, market data). Each result includes a source link "
            "and publish date. Cite sources in your answer."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "query": {
                    "type": "string",
                    "description": "Search query, e.g. 'AI agent 融资 2026'.",
                }
            },
            "required": ["query"],
        },
    },
}


def make_tool(searcher):
    """searcher: callable(query, count) -> list[dict] with title/content/link.

    Distinguishes service errors from genuinely empty results so the model
    can retry or degrade honestly instead of guessing."""
    def run(query: str, count: int = 5) -> str:
        try:
            results = searcher(query, count)
        except Exception as e:  # noqa: BLE001 - error surfaced to the model
            return (f"搜索服务调用出错:{e}。可重试一次;若仍失败,请基于已有知识"
                    "回答并明确说明数据非实时。")
        if not results:
            return (f"搜索「{query}」无结果。请基于已有知识回答,"
                    "并说明数据可能非实时。")
        lines = []
        for i, r in enumerate(results, 1):
            date = r.get("publish_date") or "未知时间"
            media = r.get("media") or "未知来源"
            summary = (r.get("content") or "")[:200]
            lines.append(
                f"{i}. {r.get('title', '')}({media},{date})\n"
                f"   摘要:{summary}\n"
                f"   链接:{r.get('link', '')}"
            )
        return "\n".join(lines)
    return run
