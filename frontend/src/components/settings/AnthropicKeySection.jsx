import { useState } from "react";
import { Check, Eye, EyeOff, Key, LoaderCircle, Trash2 } from "lucide-react";
import { getAnthropicKeyStatus, removeAnthropicKey, saveAnthropicKey } from "../../api/client";
import StatusMessage from "./StatusMessage";

export default function AnthropicKeySection({ keyStatus: initialKeyStatus }) {
  const [keyStatus, setKeyStatus] = useState(initialKeyStatus);
  const [apiKeyInput, setApiKeyInput] = useState("");
  const [showKey, setShowKey] = useState(false);
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState(null);

  const refreshStatus = async () => {
    try {
      setKeyStatus((await getAnthropicKeyStatus()).data);
    } catch (err) {
      console.error("Failed to check API key status:", err);
    }
  };

  const handleSave = async () => {
    if (!apiKeyInput.trim()) return;
    setBusy(true);
    setMessage(null);
    try {
      await saveAnthropicKey(apiKeyInput.trim());
      setMessage({ type: "success", text: "API key saved successfully." });
      setApiKeyInput("");
      await refreshStatus();
    } catch (err) {
      setMessage({ type: "error", text: err.message || "Failed to save API key." });
    } finally {
      setBusy(false);
    }
  };

  const handleRemove = async () => {
    setBusy(true);
    setMessage(null);
    try {
      await removeAnthropicKey();
      setMessage({ type: "success", text: "API key removed." });
      await refreshStatus();
    } catch (err) {
      setMessage({ type: "error", text: err.message || "Failed to remove API key." });
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="bg-slate-900/60 border border-slate-800/60 rounded-xl p-6">
      <div className="flex items-center gap-3 mb-4">
        <div className="w-10 h-10 bg-purple-600/20 rounded-lg flex items-center justify-center">
          <Key className="text-purple-400" size={20} />
        </div>
        <div>
          <h2 className="text-lg font-semibold text-slate-100">Anthropic API Key</h2>
          <p className="text-sm text-slate-400">
            Required for AI-powered game detection and metadata generation.
          </p>
        </div>
      </div>

      {keyStatus.configured ? (
        <div className="flex items-center justify-between bg-green-500/10 border border-green-500/20 rounded-lg px-4 py-3 mb-4">
          <div className="flex items-center gap-2">
            <Check className="text-green-400" size={16} />
            <span className="text-sm text-green-300">
              {"Configured "}
              <span className="text-green-400/70">({keyStatus.key_preview})</span>
            </span>
          </div>
          <button
            onClick={handleRemove}
            disabled={busy}
            className="flex items-center gap-1.5 text-sm text-red-400 hover:text-red-300 transition-colors disabled:opacity-50"
          >
            <Trash2 size={14} />
            Remove
          </button>
        </div>
      ) : (
        <div className="bg-amber-500/10 border border-amber-500/20 rounded-lg px-4 py-3 mb-4">
          <span className="text-sm text-amber-300">
            No API key configured. Detection and analysis features will be limited.
          </span>
        </div>
      )}

      <div className="space-y-3">
        <div className="relative">
          <input
            type={showKey ? "text" : "password"}
            value={apiKeyInput}
            onChange={(e) => setApiKeyInput(e.target.value)}
            placeholder="sk-ant-api03-..."
            className="w-full bg-slate-800/50 border border-slate-700/50 rounded-lg px-4 py-2.5 pr-10 text-sm text-slate-200 placeholder-slate-500 focus:outline-none focus:border-purple-500/50 focus:ring-1 focus:ring-purple-500/20"
            onKeyDown={(e) => e.key === "Enter" && handleSave()}
          />
          <button
            onClick={() => setShowKey(!showKey)}
            className="absolute right-3 top-1/2 -translate-y-1/2 text-slate-500 hover:text-slate-300 transition-colors"
          >
            {showKey ? <EyeOff size={16} /> : <Eye size={16} />}
          </button>
        </div>
        <button
          onClick={handleSave}
          disabled={!apiKeyInput.trim() || busy}
          className="w-full py-2.5 bg-purple-600 hover:bg-purple-500 disabled:bg-slate-700 disabled:text-slate-500 text-white text-sm font-medium rounded-lg transition-colors flex items-center justify-center gap-2"
        >
          {busy ? <LoaderCircle className="animate-spin" size={16} /> : <Key size={16} />}
          {keyStatus.configured ? "Update API Key" : "Save API Key"}
        </button>
      </div>

      <StatusMessage message={message} />

      <p className="mt-4 text-xs text-slate-500">
        Your API key is stored locally in the app database and never sent to any third party. Get a key at{" "}
        <a
          href="https://console.anthropic.com/"
          target="_blank"
          rel="noopener noreferrer"
          className="text-purple-400 hover:text-purple-300"
        >
          console.anthropic.com
        </a>
      </p>
    </div>
  );
}
