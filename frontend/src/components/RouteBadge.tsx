interface RouteBadgeProps {
  dim: string;
}

const DIM_NAMES: Record<string, string> = {
  trend: "技术趋势",
  jobs: "就业行情",
  industry: "行业动态",
  learning: "学习方向",
  general: "通用",
};

export function RouteBadge({ dim }: RouteBadgeProps) {
  return (
    <span className="rounded border border-info/40 px-1.5 py-0.5 font-mono text-xs text-info">
      {DIM_NAMES[dim] ?? dim}
    </span>
  );
}