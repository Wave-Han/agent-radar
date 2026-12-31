"""ask_agent tool: consult another A2A agent over the standard protocol.

`ask_fn` is injected as a sync callable (question, agent_url) -> str —
the CLI wires it to the a2a-sdk client (async bridged via asyncio.run);
tests inject fakes. Failures degrade to an error observation (the tool
layer never raises), empty answers degrade to an explicit note."""

SPEC = {
    "type": "function",
    "function": {
        "name": "ask_agent",
        "description": (
            "Consult another A2A agent over the standard agent-to-agent "
            "protocol and return its full answer. Use when another agent's "
            "expertise would improve the answer."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "question": {
                    "type": "string",
                    "description": "The question to ask the external agent.",
                },
                "agent_url": {
                    "type": "string",
                    "description": (
                        "The agent's A2A base URL ending with / "
                        "(its card lives at /.well-known/agent-card.json)."
                    ),
                },
            },
            "required": ["question", "agent_url"],
        },
    },
}


def make_tool(ask_fn):
    """ask_fn: callable(question: str, agent_url: str) -> str."""
    if ask_fn is None:
        def run_unconfigured(question: str, agent_url: str,
                             **_extra_model_kwargs) -> str:
            return ("ask_agent 未配置(AGENT_RADAR_A2A_URL 未设置或不可用)。"
                    "跳过外部 agent 咨询,基于已有能力回答。")
        return run_unconfigured

    def run(question: str, agent_url: str, **_extra_model_kwargs) -> str:
        try:
            answer = ask_fn(question, agent_url)
        except Exception as e:  # noqa: BLE001 - error observation, never raise
            return f"ask_agent 调用失败({agent_url}): {e}"
        if not answer.strip():
            return (f"ask_agent({agent_url}) 返回空应答;"
                    "可能该 agent 不支持此类问题。")
        return f"【外部 A2A agent 回答】\n{answer}"
    return run