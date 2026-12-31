"""Eval report CLI: list / show / diff / gate over archived eval runs.

Consumes eval_results/ (override with AGENT_RADAR_EVAL_RESULTS_DIR).
`gate` exits non-zero when the latest route or quality eval is below
threshold — that is the CI red flag the eval workflow checks.
"""
import os
import sys

from agent_radar.eval_store import (
    EVAL_RESULTS_DIR, diff_evals, gate, list_evals, load_eval,
)


# The gate requires every one of these kinds to be present and passing;
# adding a fourth kind means editing ONLY this tuple (+ a default in
# eval_store.default_thresholds).
_GATE_KINDS = ("route", "quality", "multi_turn")


def _results_dir() -> str:
    return os.environ.get("AGENT_RADAR_EVAL_RESULTS_DIR", EVAL_RESULTS_DIR)


def _latest_two_same_kind() -> tuple[dict, dict] | None:
    items = list_evals(results_dir=_results_dir())
    if not items:
        return None
    kind = items[0]["kind"]  # newest item's kind wins
    # Kind-filter BEFORE the limit: a global truncate-then-filter would
    # drop the newest kind's second record when >=50 records of other
    # kinds are newer (same shape as the cmd_gate fix).
    same = list_evals(kind=kind, limit=2, results_dir=_results_dir())
    if len(same) < 2:
        return None
    # baseline (older) first, newest second: diff reads old -> new
    return same[1], same[0]


def cmd_list() -> None:
    items = list_evals(results_dir=_results_dir())
    if not items:
        print("暂无 eval 记录。")
        return
    for it in items:
        print(f"{it['id']}  {it['kind']}  accuracy={it['accuracy']}")


def cmd_show(eval_id: str) -> None:
    record = load_eval(eval_id, results_dir=_results_dir())
    if record is None:
        print(f"未找到 eval: {eval_id}")
        raise SystemExit(1)
    print(f"eval: {record['id']}  kind={record['kind']}")
    print(f"models: {record.get('models', {})}")
    print(f"accuracy: {record.get('accuracy')}  "
          f"passed_threshold={record.get('passed_threshold')}")
    for case in record.get("cases", []):
        mark = "PASS" if case.get("passed") else "FAIL"
        print(f"  [{mark}] {case.get('question')}")


def cmd_diff(eval_ids: list[str]) -> None:
    if len(eval_ids) >= 2:
        a = load_eval(eval_ids[0], results_dir=_results_dir())
        b = load_eval(eval_ids[1], results_dir=_results_dir())
        if a is None or b is None:
            print("未找到指定的 eval 记录。")
            raise SystemExit(1)
        if a.get("kind") != b.get("kind"):
            print(f"注意:两次记录 kind 不同({a.get('kind')} vs {b.get('kind')}),"
                  f"case 集不重叠;以下 removed/added 只是两份列表各自对照,"
                  f"不代表回归或改善。")
    else:
        pair = _latest_two_same_kind()
        if pair is None:
            items = list_evals(limit=1, results_dir=_results_dir())
            kind = items[0]["kind"] if items else "?"
            print(f"{kind} kind 只有不足两次记录,无法对比"
                  f"(最新 kind:{kind};需要至少两次同 kind eval)。")
            return
        a = load_eval(pair[0]["id"], results_dir=_results_dir())
        b = load_eval(pair[1]["id"], results_dir=_results_dir())
    d = diff_evals(a or {}, b or {})
    for case in d["regressions"]:
        print(f"⚠️ PASS→FAIL  {case.get('question')}")
    for case in d["improvements"]:
        print(f"+ FAIL→PASS  {case.get('question')}")
    for case in d["removed"]:
        print(f"- removed    {case.get('question')}")
    for case in d["added"]:
        print(f"+ added      {case.get('question')}")
    print(f"accuracy: {(a or {}).get('accuracy')} → {(b or {}).get('accuracy')}"
          f" ({d['accuracy_change']:+.3f})")


def cmd_gate() -> None:
    # Per-kind lookup: kind-filter BEFORE limit, so a rare kind's newest
    # record is never pushed off the list by newer records of other kinds.
    latest: dict[str, dict] = {}
    missing = []
    for kind in _GATE_KINDS:
        items = list_evals(kind=kind, limit=1, results_dir=_results_dir())
        if items:
            latest[kind] = items[0]
        else:
            missing.append(kind)
    if missing:
        print(f"缺少 eval 类别: {', '.join(missing)} — 先运行对应 eval 再执行门禁。")
        raise SystemExit(1)
    failed = []
    for kind in _GATE_KINDS:
        record = load_eval(latest[kind]["id"], results_dir=_results_dir())
        if record is None or not gate(record):
            failed.append(latest[kind])
    if failed:
        for item in failed:
            print(f"红牌: {item['kind']} eval {item['id']} "
                  f"accuracy={item['accuracy']} 低于阈值")
        raise SystemExit(1)
    print(f"PASS(绿牌): {' / '.join(_GATE_KINDS)} 均达阈值")


def main(argv: list[str] | None = None) -> None:
    """Entry: list (default) / show <id> / diff [a b] / gate."""
    # Round-14 bug class: ⚠️/→ crash under GBK redirection on Windows.
    from agent_radar.config import ensure_utf8_stdout
    ensure_utf8_stdout()
    argv = list(sys.argv[1:]) if argv is None else list(argv)
    cmd = argv[0] if argv else "list"
    if cmd == "list":
        cmd_list()
    elif cmd == "show" and len(argv) >= 2:
        cmd_show(argv[1])
    elif cmd == "diff":
        cmd_diff(argv[1:])
    elif cmd == "gate":
        cmd_gate()
    else:
        print("用法: python -m agent_radar.eval_report "
              "[list | show <id> | diff [a b] | gate]")
        raise SystemExit(2)


if __name__ == "__main__":
    main()