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
    """searcher: callable(query, count) -> list[dict] with title/content/link."""
    def run(query: str, count: int = 5) -> str:
        results = searcher(query, count)
        if not results:
            return ("搜索无结果或搜索服务暂不可用。请在回答中说明数据时效局限,"
                    "不要编造实时信息。")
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
