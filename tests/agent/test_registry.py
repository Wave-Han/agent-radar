import pytest

from agent_radar.agent.registry import ToolRegistry


def _spec(name):
    return {"type": "function", "function": {
        "name": name, "parameters": {"type": "object", "properties": {}}}}


def test_register_export_and_dispatch():
    reg = ToolRegistry()
    reg.register(_spec("echo"), lambda **kw: "echoed")
    assert reg.to_tools_param() == [_spec("echo")]
    assert reg.execute("echo", {}) == "echoed"


def test_execute_returns_error_string_on_exception():
    reg = ToolRegistry()

    def boom(**kw):
        raise RuntimeError("nope")

    reg.register(_spec("boom"), boom)
    out = reg.execute("boom", {})
    assert "failed" in out and "nope" in out


def test_execute_unknown_tool_returns_error_string():
    # Runtime leniency: a model-emitted call for an unregistered tool
    # (e.g. GLM's built-in web_search) becomes an observation the model
    # can recover from, not a crash. Wiring typos stay fail-fast in subset().
    reg = ToolRegistry()
    reg.register(_spec("a"), lambda **kw: "A")
    out = reg.execute("web_search", {})
    assert "failed" in out and "web_search" in out


def test_subset_returns_filtered_registry():
    reg = ToolRegistry()
    reg.register(_spec("a"), lambda **kw: "A")
    reg.register(_spec("b"), lambda **kw: "B")
    sub = reg.subset(["b"])
    assert sub.names() == ["b"]
    assert sub.execute("b", {}) == "B"
    assert [s["function"]["name"] for s in sub.to_tools_param()] == ["b"]


def test_subset_fail_fast_on_unknown_name():
    reg = ToolRegistry()
    reg.register(_spec("a"), lambda **kw: "A")
    with pytest.raises(KeyError):
        reg.subset(["a", "nope"])


def test_subset_does_not_mutate_original():
    reg = ToolRegistry()
    reg.register(_spec("a"), lambda **kw: "A")
    reg.register(_spec("b"), lambda **kw: "B")
    reg.subset(["a"])
    assert reg.names() == ["a", "b"]


def test_subset_names_are_canonical_sorted_order():
    # frozenset iteration order varies per process (PYTHONHASHSEED);
    # subset output must be stable so the tools array sent to the
    # model is reproducible across restarts.
    reg = ToolRegistry()
    for n in ["c", "a", "b"]:
        reg.register(_spec(n), lambda **kw: "ok")
    sub = reg.subset(["b", "c", "a"])
    assert sub.names() == ["a", "b", "c"]
