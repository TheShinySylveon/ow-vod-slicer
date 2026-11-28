// Simple horizontal bar list; bar widths are relative to the largest count.
export default function HorizontalBarChart({ items, colorClass = "bg-blue-500", label = "name" }) {
  if (!items || items.length === 0) {
    return <div className="text-sm text-slate-600 italic">No data yet</div>;
  }

  const maxCount = Math.max(...items.map((item) => item.count));

  return (
    <div className="space-y-2">
      {items.map((item) => {
        const widthPercent = maxCount > 0 ? (item.count / maxCount) * 100 : 0;
        return (
          <div key={item[label]} className="flex items-center gap-3">
            <span className="w-28 text-sm text-slate-300 truncate" title={item[label]}>
              {item[label]}
            </span>
            <div className="flex-1 h-6 bg-slate-800/80 rounded-full overflow-hidden">
              <div
                className={`h-full ${colorClass} rounded-full transition-all duration-500`}
                style={{ width: `${widthPercent}%` }}
              />
            </div>
            <span className="text-xs text-slate-500 w-8 text-right font-mono">{item.count}</span>
          </div>
        );
      })}
    </div>
  );
}
