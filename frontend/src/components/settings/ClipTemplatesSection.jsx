import { useState } from "react";
import { FileText, Info, LoaderCircle, Save, Tag } from "lucide-react";
import { saveClipTemplates } from "../../api/client";
import StatusMessage from "./StatusMessage";

const TEMPLATE_VARIABLES = ["{hero}", "{map}", "{result}", "{number}"];

const VARIABLE_DESCRIPTIONS = {
  "{hero}": "Hero name (e.g. Kiriko)",
  "{map}": "Map name (e.g. King's Row)",
  "{result}": "Game result (Victory/Defeat/Draw)",
};

// Fills the title template with sample values. Only the first occurrence of
// each placeholder is replaced (String.replace with a string pattern).
function previewTitle(template) {
  return template
    .replace("{hero}", "Kiriko")
    .replace("{Hero}", "Kiriko")
    .replace("{map}", "King's Row")
    .replace("{Map}", "King's Row")
    .replace("{result}", "Victory")
    .replace("{Result}", "Victory")
    .replace("{number}", "1");
}

export default function ClipTemplatesSection({ initialTemplates }) {
  const [templates, setTemplates] = useState(initialTemplates);
  const [saving, setSaving] = useState(false);
  const [message, setMessage] = useState(null);
  const [dirty, setDirty] = useState(false);

  const updateField = (field, value) => {
    setTemplates((prev) => ({ ...prev, [field]: value }));
    setDirty(true);
    setMessage(null);
  };

  const handleSave = async () => {
    setSaving(true);
    setMessage(null);
    try {
      await saveClipTemplates(templates);
      setMessage({ type: "success", text: "Clip templates saved." });
      setDirty(false);
    } catch (err) {
      setMessage({ type: "error", text: err.message || "Failed to save templates." });
    } finally {
      setSaving(false);
    }
  };

  const titlePreview = previewTitle(templates.title_template);

  return (
    <div className="bg-slate-900/60 border border-slate-800/60 rounded-xl p-6">
      <div className="flex items-center gap-3 mb-4">
        <div className="w-10 h-10 bg-emerald-600/20 rounded-lg flex items-center justify-center">
          <FileText className="text-emerald-400" size={20} />
        </div>
        <div>
          <h2 className="text-lg font-semibold text-slate-100">Clip Templates</h2>
          <p className="text-sm text-slate-400">
            Configure how clip titles, descriptions, and tags are auto-generated.
          </p>
        </div>
      </div>

      <div className="bg-slate-800/40 border border-slate-700/40 rounded-lg px-4 py-3 mb-4">
        <div className="flex items-center gap-1.5 text-xs font-medium text-slate-400 mb-2">
          <Info size={12} />
          Available variables
        </div>
        <div className="flex flex-wrap gap-2">
          {TEMPLATE_VARIABLES.map((variable) => (
            <code
              key={variable}
              className="px-2 py-0.5 bg-slate-700/60 rounded text-xs text-emerald-300 font-mono cursor-default"
              title={VARIABLE_DESCRIPTIONS[variable] ?? "Game number in the session"}
            >
              {variable}
            </code>
          ))}
        </div>
      </div>

      <div className="space-y-3">
        <div>
          <label className="text-xs font-medium text-slate-400 mb-1 block">Title Template</label>
          <input
            type="text"
            value={templates.title_template}
            onChange={(e) => updateField("title_template", e.target.value)}
            placeholder="{hero} on {map} - {result}"
            className="w-full bg-slate-800/50 border border-slate-700/50 rounded-lg px-4 py-2.5 text-sm text-slate-200 placeholder-slate-500 focus:outline-none focus:border-emerald-500/50 focus:ring-1 focus:ring-emerald-500/20 font-mono"
          />
          {templates.title_template && (
            <p className="text-xs text-slate-500 mt-1">
              {"Preview: "}
              <span className="text-slate-300">{titlePreview}</span>
            </p>
          )}
        </div>

        <div>
          <label className="text-xs font-medium text-slate-400 mb-1 block">Description Template</label>
          <textarea
            value={templates.description_template}
            onChange={(e) => updateField("description_template", e.target.value)}
            rows={3}
            placeholder={"Competitive {hero} gameplay on {map}.\nWatch the full stream on Twitch!"}
            className="w-full bg-slate-800/50 border border-slate-700/50 rounded-lg px-4 py-2.5 text-sm text-slate-200 placeholder-slate-500 focus:outline-none focus:border-emerald-500/50 focus:ring-1 focus:ring-emerald-500/20 resize-y"
          />
          <p className="text-xs text-slate-500 mt-1">
            Your social links from Creator Profile will be appended automatically.
          </p>
        </div>

        <div>
          <label className="text-xs font-medium text-slate-400 mb-1 flex items-center gap-1">
            <Tag size={10} />
            {" Default Tags"}
          </label>
          <input
            type="text"
            value={templates.default_tags}
            onChange={(e) => updateField("default_tags", e.target.value)}
            placeholder="overwatch, ow2, gaming, ranked"
            className="w-full bg-slate-800/50 border border-slate-700/50 rounded-lg px-4 py-2.5 text-sm text-slate-200 placeholder-slate-500 focus:outline-none focus:border-emerald-500/50 focus:ring-1 focus:ring-emerald-500/20"
          />
          <p className="text-xs text-slate-500 mt-1">
            Comma-separated. These are added to every clip on top of auto-generated Overwatch tags.
          </p>
        </div>

        <button
          onClick={handleSave}
          disabled={!dirty || saving}
          className="w-full py-2.5 bg-emerald-600 hover:bg-emerald-500 disabled:bg-slate-700 disabled:text-slate-500 text-white text-sm font-medium rounded-lg transition-colors flex items-center justify-center gap-2"
        >
          {saving ? <LoaderCircle className="animate-spin" size={16} /> : <Save size={16} />}
          Save Templates
        </button>
      </div>

      <StatusMessage message={message} />
    </div>
  );
}
