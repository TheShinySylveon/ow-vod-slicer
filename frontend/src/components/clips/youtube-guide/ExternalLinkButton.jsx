import { ExternalLink } from "lucide-react";

/** Button that opens an external URL (via the supplied openLink handler). */
export default function ExternalLinkButton({ href, openLink, children }) {
  return (
    <button
      onClick={() => openLink(href)}
      className="inline-flex items-center gap-1.5 px-3 py-1.5 bg-blue-500/15 hover:bg-blue-500/25 border border-blue-500/30 text-blue-300 text-sm font-medium rounded-lg transition-colors"
    >
      {children}
      <ExternalLink size={14} />
    </button>
  );
}
