export default function SectionHeader({ title, icon: Icon }) {
  return (
    <div className="flex items-center gap-2.5 mb-4">
      {Icon && <Icon size={18} className="text-purple-400" />}
      <h2 className="text-lg font-semibold text-slate-200">{title}</h2>
    </div>
  );
}
