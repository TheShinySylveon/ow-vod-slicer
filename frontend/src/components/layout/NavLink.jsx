import { Link } from "react-router-dom";

export default function NavLink({ to, active, icon: Icon, label }) {
  return (
    <Link
      to={to}
      className={`flex items-center gap-2 px-3.5 py-2 rounded-lg text-sm font-medium transition-all duration-150 ${
        active
          ? "bg-purple-600 text-white shadow-md shadow-purple-500/20"
          : "text-slate-400 hover:text-slate-200 hover:bg-slate-800/70"
      }`}
    >
      <Icon size={16} />
      {label}
    </Link>
  );
}
