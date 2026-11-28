import { useState } from "react";
import { Check, Copy } from "lucide-react";

/** Read-only URL with a copy-to-clipboard button. */
export default function CopyableUrl({ url }) {
  const [copied, setCopied] = useState(false);

  const handleCopy = async () => {
    try {
      await navigator.clipboard.writeText(url);
      setCopied(true);
      setTimeout(() => setCopied(false), 2000);
    } catch {
      // Fallback for environments without the async clipboard API
      const textarea = document.createElement("textarea");
      textarea.value = url;
      document.body.appendChild(textarea);
      textarea.select();
      document.execCommand("copy");
      document.body.removeChild(textarea);
      setCopied(true);
      setTimeout(() => setCopied(false), 2000);
    }
  };

  return (
    <div className="mt-2 flex items-center gap-2">
      <code className="flex-1 px-3 py-2 bg-slate-800 border border-slate-700 rounded-lg text-purple-300 text-xs break-all">
        {url}
      </code>
      <button
        onClick={handleCopy}
        className={`p-2 rounded-lg transition-colors ${copied ? "bg-green-500/20 text-green-400" : "bg-slate-700 hover:bg-slate-600 text-slate-400"}`}
        title={copied ? "Copied!" : "Copy"}
      >
        {copied ? <Check size={16} /> : <Copy size={16} />}
      </button>
    </div>
  );
}
