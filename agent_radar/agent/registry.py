"""Tool registry: register schemas, export for the model, dispatch calls."""
from dataclasses import dataclass
from typing import Callable, Iterable


@dataclass
class Tool:
    name: str
    spec: dict
    fn: Callable[..., str]


class ToolRegistry:
    def __init__(self):
        self._tools: dict[str, Tool] = {}

    def register(self, spec: dict, fn: Callable[..., str]) -> None:
        name = spec["function"]["name"]
        self._tools[name] = Tool(name, spec, fn)

    def get(self, name: str) -> Tool:
        return self._tools[name]

    def to_tools_param(self) -> list[dict]:
        return [t.spec for t in self._tools.values()]

    def execute(self, name: str, arguments: dict) -> str:
        # Runtime leniency by design: a model-emitted call for an
        # unregistered tool (e.g. GLM's built-in web_search) becomes an
        # error observation the model can recover from. Wiring-time typos
        # are caught by subset()'s fail-fast instead.
        tool = self._tools.get(name)
        if tool is None:
            return (f"Tool '{name}' failed: unknown tool "
                    f"(registered: {self.names()})")
        try:
            return tool.fn(**arguments)
        except Exception as e:  # noqa: BLE001 - return error string to the model
            return f"Tool '{name}' failed: {e}"

    def subset(self, names: Iterable[str]) -> "ToolRegistry":
        """Return a new registry holding only the named tools (shared Tool objects).

        Fails fast on unknown names so typos surface at wiring time,
        not on the first expert turn. Output order is canonical (sorted)
        so the tools array sent to the model is reproducible across
        processes regardless of the input iterable's order.
        """
        wanted = sorted(names)
        unknown = [n for n in wanted if n not in self._tools]
        if unknown:
            raise KeyError(
                f"unknown tool names in subset: {unknown}; "
                f"registered: {self.names()}"
            )
        sub = ToolRegistry()
        for n in wanted:
            sub._tools[n] = self._tools[n]
        return sub

    def names(self) -> list[str]:
        return list(self._tools)
