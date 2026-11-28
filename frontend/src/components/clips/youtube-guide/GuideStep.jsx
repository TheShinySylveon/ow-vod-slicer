/** A numbered instruction row in the YouTube setup guide. */
export default function GuideStep({ number, children }) {
  return (
    <div className="flex items-start gap-3">
      <span className="flex-shrink-0 w-6 h-6 bg-slate-700 text-slate-300 rounded-full flex items-center justify-center text-xs font-bold mt-0.5">
        {number}
      </span>
      <div className="text-sm text-slate-300 leading-relaxed">{children}</div>
    </div>
  );
}
