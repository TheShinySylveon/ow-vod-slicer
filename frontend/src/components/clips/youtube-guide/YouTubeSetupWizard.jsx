import { useState } from "react";
import { ArrowLeft, ArrowRight, Check, LoaderCircle, X } from "lucide-react";
import YoutubeIcon from "../../YoutubeIcon";
import { saveYouTubeSetup } from "../../../api/client";
import IntroStep from "./IntroStep";
import CreateProjectStep from "./CreateProjectStep";
import EnableApiStep from "./EnableApiStep";
import ConsentScreenStep from "./ConsentScreenStep";
import CredentialsStep from "./CredentialsStep";
import PasteKeysStep from "./PasteKeysStep";

const WIZARD_STEPS = [
  {
    id: "intro",
    title: "Upload Clips to YouTube",
    subtitle: "Let's get you set up — takes about 5 minutes",
  },
  {
    id: "create-project",
    title: "Create a Google Project",
    subtitle: "Step 1 of 4",
  },
  {
    id: "enable-api",
    title: "Turn On the YouTube Feature",
    subtitle: "Step 2 of 4",
  },
  {
    id: "consent-screen",
    title: "Set Up the Login Screen",
    subtitle: "Step 3 of 4",
  },
  { id: "credentials", title: "Get Your Keys", subtitle: "Step 4 of 4" },
  { id: "paste", title: "Paste Your Keys", subtitle: "Almost done!" },
];

/** Step-by-step modal that walks the user through creating Google OAuth credentials for YouTube uploads. */
export default function YouTubeSetupWizard({ isOpen, onClose, onComplete }) {
  const [stepIndex, setStepIndex] = useState(0);
  const [clientId, setClientId] = useState("");
  const [clientSecret, setClientSecret] = useState("");
  const [showSecret, setShowSecret] = useState(false);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState("");

  if (!isOpen) return null;

  const step = WIZARD_STEPS[stepIndex];
  const isPasteStep = step.id === "paste";

  const handleSave = async () => {
    if (!clientId.trim() || !clientSecret.trim()) {
      setError("Both fields are required.");
      return;
    }
    setSaving(true);
    setError("");
    try {
      await saveYouTubeSetup(clientId.trim(), clientSecret.trim());
      onComplete?.();
    } catch (err) {
      setError(err.message || "Something went wrong. Double-check your keys and try again.");
    } finally {
      setSaving(false);
    }
  };

  const openLink = (url) => {
    window.open(url, "_blank", "noopener,noreferrer");
  };

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/70 backdrop-blur-sm p-4">
      <div className="bg-slate-900 border border-slate-700 rounded-2xl shadow-2xl max-w-2xl w-full max-h-[90vh] overflow-y-auto">
        {/* Header */}
        <div className="flex items-center justify-between px-6 pt-5 pb-2 sticky top-0 bg-slate-900 z-10">
          <div className="flex items-center gap-3">
            <div className="w-8 h-8 bg-red-500/20 rounded-lg flex items-center justify-center">
              <YoutubeIcon size={18} className="text-red-400" />
            </div>
            <div>
              <h2 className="text-lg font-bold text-slate-100">{step.title}</h2>
              <p className="text-xs text-slate-500">{step.subtitle}</p>
            </div>
          </div>
          <button onClick={onClose} className="text-slate-500 hover:text-slate-300 transition-colors">
            <X size={20} />
          </button>
        </div>

        {/* Progress bar */}
        <div className="flex gap-1.5 px-6 py-3">
          {WIZARD_STEPS.map((_, index) => (
            <div
              key={index}
              className={`h-1 flex-1 rounded-full transition-colors ${index <= stepIndex ? "bg-red-500" : "bg-slate-700"}`}
            />
          ))}
        </div>

        {/* Step content */}
        <div className="px-6 pb-4">
          {step.id === "intro" && <IntroStep />}
          {step.id === "create-project" && <CreateProjectStep openLink={openLink} />}
          {step.id === "enable-api" && <EnableApiStep openLink={openLink} />}
          {step.id === "consent-screen" && <ConsentScreenStep openLink={openLink} />}
          {step.id === "credentials" && <CredentialsStep openLink={openLink} />}
          {step.id === "paste" && (
            <PasteKeysStep
              clientId={clientId}
              setClientId={setClientId}
              clientSecret={clientSecret}
              setClientSecret={setClientSecret}
              showSecret={showSecret}
              setShowSecret={setShowSecret}
              error={error}
            />
          )}
        </div>

        {/* Footer navigation */}
        <div className="flex items-center justify-between px-6 py-4 border-t border-slate-800 sticky bottom-0 bg-slate-900">
          <div>
            {stepIndex > 0 ? (
              <button
                onClick={() => {
                  setStepIndex((i) => i - 1);
                  setError("");
                }}
                className="flex items-center gap-1.5 px-4 py-2 text-sm text-slate-400 hover:text-slate-200 hover:bg-slate-800 rounded-lg transition-colors"
              >
                <ArrowLeft size={16} />
                Back
              </button>
            ) : (
              <button onClick={onClose} className="text-sm text-slate-500 hover:text-slate-300 transition-colors">
                Cancel
              </button>
            )}
          </div>
          <div>
            {isPasteStep ? (
              <button
                onClick={handleSave}
                disabled={saving || !clientId.trim() || !clientSecret.trim()}
                className="flex items-center gap-2 px-5 py-2 bg-red-600 hover:bg-red-500 text-white text-sm font-medium rounded-lg transition-colors disabled:opacity-50 disabled:cursor-not-allowed"
              >
                {saving ? (
                  <>
                    <LoaderCircle size={16} className="animate-spin" />
                    Saving...
                  </>
                ) : (
                  <>
                    <Check size={16} />
                    Save & Connect
                  </>
                )}
              </button>
            ) : (
              <button
                onClick={() => setStepIndex((i) => i + 1)}
                className="flex items-center gap-2 px-5 py-2 bg-red-600 hover:bg-red-500 text-white text-sm font-medium rounded-lg transition-colors"
              >
                {stepIndex === 0 ? "Let's do it" : "Next"}
                <ArrowRight size={16} />
              </button>
            )}
          </div>
        </div>
      </div>
    </div>
  );
}
