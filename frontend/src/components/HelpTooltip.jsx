import { useState } from "react";
import { CircleQuestionMark } from "lucide-react";

const POSITIONS = {
  top: "bottom-full left-1/2 -translate-x-1/2 mb-2",
  bottom: "top-full left-1/2 -translate-x-1/2 mt-2",
  left: "right-full top-1/2 -translate-y-1/2 mr-2",
  right: "left-full top-1/2 -translate-y-1/2 ml-2",
};

/** Small "?" button that shows a tooltip on hover/click. */
export default function HelpTooltip({ text, position = "top" }) {
  const [open, setOpen] = useState(false);
  return (
    <span className="relative inline-flex items-center">
      <button
        type="button"
        onMouseEnter={() => setOpen(true)}
        onMouseLeave={() => setOpen(false)}
        onClick={() => setOpen(!open)}
        className="text-slate-500 hover:text-slate-300 transition-colors"
      >
        <CircleQuestionMark size={16} />
      </button>
      {open && (
        <div
          className={`absolute ${POSITIONS[position]} z-50 px-3 py-2 bg-slate-800 border border-slate-700 rounded-lg shadow-xl text-xs text-slate-300 max-w-xs whitespace-normal`}
        >
          {text}
          <div
            className={`absolute w-2 h-2 bg-slate-800 border border-slate-700 rotate-45
            ${
              position === "top"
                ? "top-full left-1/2 -translate-x-1/2 -mt-1 border-t-0 border-l-0"
                : position === "bottom"
                  ? "bottom-full left-1/2 -translate-x-1/2 -mb-1 border-b-0 border-r-0"
                  : ""
            }`}
          />
        </div>
      )}
    </span>
  );
}
