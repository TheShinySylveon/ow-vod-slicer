import { Check, Cog, Download, Search, SlidersHorizontal, Upload } from "lucide-react";

const STEPS = [
  { key: "upload", label: "Upload", icon: Upload, help: "Upload your VOD" },
  { key: "detect", label: "Detect", icon: Search, help: "AI finds your games" },
  { key: "review", label: "Review", icon: SlidersHorizontal, help: "Fine-tune timestamps" },
  { key: "process", label: "Process", icon: Cog, help: "Slicing clips" },
  { key: "download", label: "Clips", icon: Download, help: "Download or upload to YouTube" },
];

const STATUS_TO_STEP = { uploading: 0, detecting: 1, review: 2, processing: 3, done: 4, error: -1 };

/** Horizontal Upload → Detect → Review → Process → Clips progress indicator. */
export default function StepProgress({ currentStep, status }) {
  const current = typeof currentStep === "number" ? currentStep : (STATUS_TO_STEP[currentStep] ?? 0);

  return (
    <div className="w-full py-3">
      <div className="flex items-center justify-between max-w-2xl mx-auto px-2">
        {STEPS.map((step, i) => {
          const Icon = step.icon;
          const complete = i < current;
          const active = i === current;
          const failed = status === "error" && active;
          return (
            <div key={step.key} className="flex items-center flex-1 last:flex-none">
              <div className="flex flex-col items-center relative group">
                <div
                  className={`w-9 h-9 rounded-full flex items-center justify-center border-2 transition-all duration-300
                    ${
                      failed
                        ? "border-red-500 bg-red-500/20 text-red-400"
                        : complete
                          ? "border-green-500/60 bg-green-500/15 text-green-400"
                          : active
                            ? "border-purple-500 bg-purple-500/20 text-purple-400 ring-4 ring-purple-500/10"
                            : "border-slate-700/60 bg-slate-800/30 text-slate-600"
                    }`}
                >
                  {complete ? <Check size={16} strokeWidth={3} /> : <Icon size={16} />}
                </div>
                <span
                  className={`mt-1.5 text-[11px] font-medium whitespace-nowrap
                  ${failed ? "text-red-400" : complete ? "text-green-400/70" : active ? "text-purple-300" : "text-slate-600"}`}
                >
                  {step.label}
                </span>
                <div className="absolute -bottom-10 left-1/2 -translate-x-1/2 px-2.5 py-1 bg-slate-800 border border-slate-700 rounded-md text-[10px] text-slate-300 opacity-0 group-hover:opacity-100 transition-opacity pointer-events-none whitespace-nowrap z-10">
                  {step.help}
                </div>
              </div>
              {i < STEPS.length - 1 && (
                <div
                  className={`flex-1 h-px mx-1.5 transition-colors duration-500
                  ${i < current ? "bg-green-500/40" : i === current ? "bg-purple-500/30" : "bg-slate-800"}`}
                />
              )}
            </div>
          );
        })}
      </div>
    </div>
  );
}
