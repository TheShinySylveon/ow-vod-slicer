import { useEffect, useState } from "react";
import { ArrowRight, Scissors, Search, Upload, X } from "lucide-react";
import YoutubeIcon from "../YoutubeIcon";

export const ONBOARDED_KEY = "ow-vod-slicer-onboarded";

const SLIDES = [
  {
    icon: Upload,
    title: "Upload Your VOD",
    description:
      "Drop in your Twitch or OBS recording, plus an optional outro clip that gets added to every game automatically.",
    color: "purple",
  },
  {
    icon: Search,
    title: "Games Are Found Automatically",
    description:
      "AI scans your VOD for victory, defeat, and draw screens, then figures out where each match starts and ends.",
    color: "blue",
  },
  {
    icon: Scissors,
    title: "Review & Fine-Tune",
    description:
      "Preview each game on a visual timeline. Drag markers to adjust start/end, add or remove games, and fill in hero/map info.",
    color: "emerald",
  },
  {
    icon: YoutubeIcon,
    title: "Upload to YouTube",
    description:
      "Set titles, descriptions, and tags — then upload directly to YouTube with one click, or download as files.",
    color: "red",
  },
];

const COLORS = {
  purple: { bg: "bg-purple-500/20", text: "text-purple-400", pill: "bg-purple-500" },
  blue: { bg: "bg-blue-500/20", text: "text-blue-400", pill: "bg-blue-500" },
  emerald: { bg: "bg-emerald-500/20", text: "text-emerald-400", pill: "bg-emerald-500" },
  red: { bg: "bg-red-500/20", text: "text-red-400", pill: "bg-red-500" },
};

/** First-run walkthrough; shown until dismissed (remembered in localStorage). */
export default function Onboarding() {
  const [visible, setVisible] = useState(false);
  const [step, setStep] = useState(0);

  useEffect(() => {
    if (!localStorage.getItem(ONBOARDED_KEY)) setVisible(true);
  }, []);

  const finish = () => {
    localStorage.setItem(ONBOARDED_KEY, "true");
    setVisible(false);
  };

  if (!visible) return null;

  const slide = SLIDES[step];
  const Icon = slide.icon;
  const color = COLORS[slide.color];
  const isLast = step === SLIDES.length - 1;

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/70 backdrop-blur-sm p-4">
      <div className="bg-slate-900 border border-slate-700/60 rounded-2xl shadow-2xl max-w-md w-full overflow-hidden">
        <div className="flex items-center justify-between px-6 pt-5 pb-1">
          <h2 className="text-base font-bold text-slate-100">Welcome to OW VOD Slicer</h2>
          <button onClick={finish} className="text-slate-600 hover:text-slate-300 transition-colors p-1">
            <X size={18} />
          </button>
        </div>

        <div className="flex gap-1.5 px-6 py-3">
          {SLIDES.map((_, i) => (
            <div
              key={i}
              className={`h-1 flex-1 rounded-full transition-all duration-300 ${i <= step ? color.pill : "bg-slate-800"}`}
            />
          ))}
        </div>

        <div className="px-6 py-8 text-center">
          <div className={`w-14 h-14 ${color.bg} rounded-2xl flex items-center justify-center mx-auto mb-5`}>
            <Icon size={28} className={color.text} />
          </div>
          <h3 className="text-lg font-semibold text-slate-100 mb-2">{slide.title}</h3>
          <p className="text-slate-400 text-sm leading-relaxed max-w-xs mx-auto">{slide.description}</p>
        </div>

        <div className="flex items-center justify-between px-6 pb-5">
          <button onClick={finish} className="text-sm text-slate-600 hover:text-slate-400 transition-colors">
            Skip
          </button>
          <div className="flex gap-2">
            {step > 0 && (
              <button
                onClick={() => setStep((s) => s - 1)}
                className="px-4 py-2 text-sm text-slate-300 hover:bg-slate-800 rounded-lg transition-colors"
              >
                Back
              </button>
            )}
            <button
              onClick={() => (isLast ? finish() : setStep((s) => s + 1))}
              className={`flex items-center gap-2 px-5 py-2 ${color.pill} hover:opacity-90 text-white text-sm font-medium rounded-lg transition-all`}
            >
              {isLast ? "Let's go!" : "Next"}
              {!isLast && <ArrowRight size={14} />}
            </button>
          </div>
        </div>
      </div>
    </div>
  );
}
