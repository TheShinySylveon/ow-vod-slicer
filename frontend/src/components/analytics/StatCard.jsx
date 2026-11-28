const CARD_COLORS = {
  purple: "from-purple-500/20 to-purple-600/5 border-purple-500/20",
  blue: "from-blue-500/20 to-blue-600/5 border-blue-500/20",
  green: "from-emerald-500/20 to-emerald-600/5 border-emerald-500/20",
  red: "from-red-500/20 to-red-600/5 border-red-500/20",
  amber: "from-amber-500/20 to-amber-600/5 border-amber-500/20",
  slate: "from-slate-500/20 to-slate-600/5 border-slate-500/20",
};

const ICON_COLORS = {
  purple: "text-purple-400",
  blue: "text-blue-400",
  green: "text-emerald-400",
  red: "text-red-400",
  amber: "text-amber-400",
  slate: "text-slate-400",
};

export default function StatCard({ label, value, icon: Icon, sub, color = "purple" }) {
  return (
    <div
      className={`bg-gradient-to-br ${CARD_COLORS[color]} border rounded-xl p-5 transition-all duration-200 hover:scale-[1.02]`}
    >
      <div className="flex items-start justify-between mb-3">
        <div className="text-xs text-slate-500 uppercase tracking-wider font-medium">{label}</div>
        {Icon && <Icon size={16} className={ICON_COLORS[color]} />}
      </div>
      <div className="text-2xl font-bold text-slate-100">{value ?? "--"}</div>
      {sub && <div className="text-xs text-slate-500 mt-1">{sub}</div>}
    </div>
  );
}
