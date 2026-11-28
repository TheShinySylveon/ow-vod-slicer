import { useState } from "react";
import { Link, LoaderCircle, Save, User } from "lucide-react";
import { saveCreatorProfile } from "../../api/client";
import StatusMessage from "./StatusMessage";

const SOCIAL_LINK_FIELDS = [
  { field: "youtube_url", label: "YouTube URL", placeholder: "https://youtube.com/@yourchannel" },
  { field: "twitch_url", label: "Twitch URL", placeholder: "https://twitch.tv/yourchannel" },
  { field: "twitter_url", label: "Twitter / X URL", placeholder: "https://twitter.com/yourhandle" },
  { field: "discord_url", label: "Discord URL", placeholder: "https://discord.gg/yourserver" },
];

export default function CreatorProfileSection({ initialProfile }) {
  const [profile, setProfile] = useState(initialProfile);
  const [saving, setSaving] = useState(false);
  const [message, setMessage] = useState(null);
  const [dirty, setDirty] = useState(false);

  const updateField = (field, value) => {
    setProfile((prev) => ({ ...prev, [field]: value }));
    setDirty(true);
    setMessage(null);
  };

  const handleSave = async () => {
    setSaving(true);
    setMessage(null);
    try {
      await saveCreatorProfile(profile);
      setMessage({ type: "success", text: "Creator profile saved." });
      setDirty(false);
    } catch (err) {
      setMessage({ type: "error", text: err.message || "Failed to save profile." });
    } finally {
      setSaving(false);
    }
  };

  return (
    <div className="bg-slate-900/60 border border-slate-800/60 rounded-xl p-6">
      <div className="flex items-center gap-3 mb-4">
        <div className="w-10 h-10 bg-blue-600/20 rounded-lg flex items-center justify-center">
          <User className="text-blue-400" size={20} />
        </div>
        <div>
          <h2 className="text-lg font-semibold text-slate-100">Creator Profile</h2>
          <p className="text-sm text-slate-400">
            Your channel name and social links — auto-added to every clip description.
          </p>
        </div>
      </div>

      <div className="space-y-3">
        <div>
          <label className="text-xs font-medium text-slate-400 mb-1 block">Channel Name</label>
          <input
            type="text"
            value={profile.channel_name}
            onChange={(e) => updateField("channel_name", e.target.value)}
            placeholder="My Overwatch Channel"
            className="w-full bg-slate-800/50 border border-slate-700/50 rounded-lg px-4 py-2.5 text-sm text-slate-200 placeholder-slate-500 focus:outline-none focus:border-blue-500/50 focus:ring-1 focus:ring-blue-500/20"
          />
        </div>

        <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
          {SOCIAL_LINK_FIELDS.map(({ field, label, placeholder }) => (
            <div key={field}>
              <label className="text-xs font-medium text-slate-400 mb-1 flex items-center gap-1">
                <Link size={10} />
                {` ${label}`}
              </label>
              <input
                type="url"
                value={profile[field]}
                onChange={(e) => updateField(field, e.target.value)}
                placeholder={placeholder}
                className="w-full bg-slate-800/50 border border-slate-700/50 rounded-lg px-3 py-2 text-sm text-slate-200 placeholder-slate-500 focus:outline-none focus:border-blue-500/50 focus:ring-1 focus:ring-blue-500/20"
              />
            </div>
          ))}
        </div>

        <button
          onClick={handleSave}
          disabled={!dirty || saving}
          className="w-full py-2.5 bg-blue-600 hover:bg-blue-500 disabled:bg-slate-700 disabled:text-slate-500 text-white text-sm font-medium rounded-lg transition-colors flex items-center justify-center gap-2"
        >
          {saving ? <LoaderCircle className="animate-spin" size={16} /> : <Save size={16} />}
          Save Profile
        </button>
      </div>

      <StatusMessage message={message} />

      <p className="mt-4 text-xs text-slate-500">
        These links will be appended as a footer to every auto-generated clip description.
      </p>
    </div>
  );
}
