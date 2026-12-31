import { useEffect, useState } from "react";
import { useSearchParams } from "react-router-dom";
import type { EvalListItem, EvalRecord } from "../api/types";
import { alignEvals } from "../api/align";
import { getEval, getEvals } from "../api/client";

// Badge colors per kind (spec round 24: map, not a two-kind ternary).
const KIND_COLORS: Record<string, string> = {
  route: "border-info/40 text-info",
  quality: "border-warn/40 text-warn",
  multi_turn: "border-accent/40 text-accent",
};

function KindBadge({ kind }: { kind: string }) {
  return (
    <span
      className={`rounded border px-1.5 py-0.5 font-mono text-xs ${
        KIND_COLORS[kind] ?? "border-border text-text-dim"
      }`}
    >
      {kind}
    </span>
  );
}

function caseScore(record: EvalRecord): string {
  const passed = record.cases.filter((c) => c.passed).length;
  return `${passed}/${record.cases.length}`;
}

function EvalDetail({ record }: { record: EvalRecord }) {
  return (
    <div className="mt-4 space-y-2">
      <div className="flex items-baseline gap-4 font-mono text-xs text-text-dim">
        <span className={record.passed_threshold ? "text-accent" : "text-down"}>
          {record.passed_threshold ? "PASS(达标)" : "FAIL(低于阈值)"}
        </span>
        <span>accuracy {record.accuracy}</span>
        <span>{caseScore(record)} cases</span>
        <span>
          阈值 {record.thresholds[record.kind] ?? "-"}
        </span>
      </div>
      <div className="overflow-x-auto rounded-lg border border-border bg-surface">
        <table className="w-full font-mono text-xs">
          <tbody>
            {record.cases.map((c, i) => (
              <tr
                key={`${c.question}-${i}`}
                className="border-b border-border/60 last:border-b-0"
              >
                <td className="px-3 py-2">
                  <span className={c.passed ? "text-accent" : "text-down"}>
                    {c.passed ? "PASS" : "FAIL"}
                  </span>
                </td>
                <td className="px-3 py-2 text-text">{c.question}</td>
                <td className="px-3 py-2 text-text-dim">
                  {c.judge
                    ? `judge ${c.judge.passed}/${c.judge.total}`
                    : (c.actual ?? "")}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  );
}

function EvalDiffView({ a, b }: { a: EvalRecord; b: EvalRecord }) {
  const d = alignEvals(a, b);
  return (
    <div className="mt-4 space-y-1 rounded-lg border border-border bg-surface p-3">
      <div className="font-mono text-xs text-text-dim">
        {a.id.slice(0, 20)}… vs {b.id.slice(0, 20)}… · accuracy
        <span className={d.accuracyChange >= 0 ? "text-accent" : "text-down"}>
          {" "}
          {d.accuracyChange >= 0 ? "+" : ""}
          {d.accuracyChange.toFixed(3)}
        </span>
      </div>
      {d.regressions.map((c) => (
        <div key={c.question} className="font-mono text-xs text-down">
          ⚠ 回归 PASS→FAIL · {c.question}
        </div>
      ))}
      {d.improvements.map((c) => (
        <div key={c.question} className="font-mono text-xs text-accent">
          + 改善 FAIL→PASS · {c.question}
        </div>
      ))}
      {d.added.map((c) => (
        <div key={c.question} className="font-mono text-xs text-info">
          + 新增 · {c.question}
        </div>
      ))}
      {d.removed.map((c) => (
        <div key={c.question} className="font-mono text-xs text-text-dim">
          - 移除 · {c.question}
        </div>
      ))}
      {d.regressions.length === 0 &&
        d.improvements.length === 0 &&
        d.added.length === 0 &&
        d.removed.length === 0 && (
          <div className="font-mono text-xs text-text-dim">
            case 级无变化
          </div>
        )}
    </div>
  );
}

export function EvalPage() {
  const [items, setItems] = useState<EvalListItem[] | null>(null);
  const [failed, setFailed] = useState(false);
  const [params, setParams] = useSearchParams();
  const selected = params.get("id");
  const diffing = params.get("diff") === "1";
  const [detail, setDetail] = useState<EvalRecord | null>(null);
  const [pair, setPair] = useState<[EvalRecord, EvalRecord] | null>(null);
  const [emptyDiff, setEmptyDiff] = useState(false);

  useEffect(() => {
    let alive = true;
    setItems(null);
    setFailed(false);
    getEvals()
      .then((list) => alive && setItems(list))
      .catch(() => alive && setFailed(true));
    return () => {
      alive = false;
    };
  }, []);

  useEffect(() => {
    let alive = true;
    setDetail(null);
    setPair(null);
    setEmptyDiff(false);
    if (!items) {
      return;
    }
    if (diffing) {
      // diff the latest two of the same kind
      const kinds = [...new Set(items.map((i) => i.kind))];
      const kind = kinds[0];
      const same = items.filter((i) => i.kind === kind).slice(0, 2);
      if (same.length === 2) {
        Promise.all([getEval(same[1].id), getEval(same[0].id)])
          .then(([a, b]) => alive && setPair([a, b]))
          .catch(() => alive && setFailed(true));
      } else {
        // 22b deferred: fewer than 2 same-kind records used to render a
        // silent blank page — say so instead.
        setEmptyDiff(true);
      }
      return;
    }
    if (selected) {
      getEval(selected)
        .then((r) => alive && setDetail(r))
        .catch(() => alive && setFailed(true));
    }
    return () => {
      alive = false;
    };
  }, [items, selected, diffing]);

  if (failed) {
    return (
      <div className="px-6 py-6 font-mono text-sm text-down">
        eval 记录加载失败 — 先运行 python -m agent_radar.evals / eval_quality 生成记录
      </div>
    );
  }
  if (!items) {
    return (
      <div className="px-6 py-6 font-mono text-sm text-text-dim">加载中…</div>
    );
  }

  return (
    <div className="mx-auto max-w-4xl px-6 py-6">
      <div className="flex items-center justify-between">
        <h2 className="font-mono text-base text-text">回归评测(eval)</h2>
        <button
          className={`rounded border px-3 py-1.5 font-mono text-xs transition-colors ${
            diffing
              ? "border-accent/60 text-accent"
              : "border-border text-text-dim hover:border-accent/40 hover:text-accent"
          }`}
          onClick={() => setParams(diffing ? {} : { diff: "1" })}
        >
          对比最近两次
        </button>
      </div>
      {items.length === 0 && (
        <div className="mt-4 font-mono text-sm text-text-dim">
          暂无记录 — 运行 evals / eval_quality 后落盘 eval_results/。
        </div>
      )}
      {!diffing && (
        <div className="mt-4 space-y-1">
          {items.map((item) => (
            <button
              key={item.id}
              className={`block w-full rounded border px-3 py-2 text-left font-mono text-xs transition-colors ${
                selected === item.id
                  ? "border-accent/50 bg-surface-2"
                  : "border-border bg-surface hover:border-accent/40 hover:bg-surface-2"
              }`}
              onClick={() =>
                setParams(selected === item.id ? {} : { id: item.id })
              }
            >
              <KindBadge kind={item.kind} />
              <span
                className={`ml-2 ${
                  (item.passed_threshold ??
                    item.accuracy >=
                      (item.kind === "route" ? 0.9 : 0.7))
                    ? "text-accent"
                    : "text-down"
                }`}
              >
                accuracy {item.accuracy}
              </span>
              <span className="ml-2 text-text-dim">{item.timestamp}</span>
            </button>
          ))}
        </div>
      )}
      {diffing && emptyDiff && !pair && (
        <div className="mt-4 rounded-lg border border-border bg-surface px-4 py-3 font-mono text-xs text-text-dim">
          {items[0]?.kind} 只有
          {items.filter((i) => i.kind === items[0]?.kind).length}{" "}
          条记录,至少需要两次同 kind eval 才能对比。
        </div>
      )}
      {diffing && pair && <EvalDiffView a={pair[0]} b={pair[1]} />}
      {!diffing && detail && <EvalDetail record={detail} />}
    </div>
  );
}