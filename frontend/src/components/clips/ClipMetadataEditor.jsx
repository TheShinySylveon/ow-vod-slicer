import { useEffect, useState } from "react";
import { FileText, LoaderCircle, Map as MapIcon, Save, Shield, Sparkles, Tag, Trophy, WandSparkles, X } from "lucide-react";
import YoutubeIcon from "../YoutubeIcon";
import HelpTooltip from "../HelpTooltip";
import { generateClipMetadata } from "../../api/client";

const MAX_TAGS = 30;

/** Split a comma-separated tag string into a clean array. */
const parseTags = (tagString) =>
  tagString
    .split(",")
    .map((tag) => tag.trim())
    .filter(Boolean);

/** Title / description / tags editor for a single clip's YouTube metadata. */
export default function ClipMetadataEditor({ clip, onSave, onError, saving = false }) {
  const [title, setTitle] = useState(clip?.title || "");
  const [description, setDescription] = useState(clip?.description || "");
  const [tagInput, setTagInput] = useState("");
  const [tags, setTags] = useState([]);
  const [dirty, setDirty] = useState(false);
  const [autoFilling, setAutoFilling] = useState(false);

  const hasAiSuggestions = clip?.ai_title || clip?.ai_description || clip?.ai_tags;
  const canAutoFill = clip?.hero || clip?.map_name;

  // Reset the form whenever the clip changes
  useEffect(() => {
    if (!clip) return;
    setTitle(clip.title || `Game ${(clip.order_index || 0) + 1}`);
    setDescription(clip.description || "");
    setTags(clip.tags && typeof clip.tags == "string" ? parseTags(clip.tags) : []);
    setDirty(false);
  }, [clip]);

  const applyAiSuggestions = () => {
    if (clip.ai_title) setTitle(clip.ai_title);
    if (clip.ai_description) setDescription(clip.ai_description);
    if (clip.ai_tags && typeof clip.ai_tags == "string") setTags(parseTags(clip.ai_tags));
    setDirty(true);
  };

  const handleAutoFill = async () => {
    setAutoFilling(true);
    try {
      const generated = (
        await generateClipMetadata({
          hero: clip.hero || null,
          map_name: clip.map_name || null,
          game_result: clip.game_result || null,
          game_number: clip.order_index == null ? null : clip.order_index + 1,
        })
      ).data;
      if (generated.title) setTitle(generated.title);
      if (generated.description) setDescription(generated.description);
      if (generated.tags) setTags(parseTags(generated.tags));
      setDirty(true);
    } catch (err) {
      const detail = err?.response?.data?.detail || err?.message || "Unknown error";
      const message = `Auto-fill failed: ${typeof detail == "string" ? detail : JSON.stringify(detail)}`;
      if (onError) onError(message);
      else console.error(message);
    } finally {
      setAutoFilling(false);
    }
  };

  const addTag = () => {
    const tag = tagInput.trim();
    if (tag && !tags.includes(tag) && tags.length < MAX_TAGS) {
      setTags([...tags, tag]);
      setTagInput("");
      setDirty(true);
    }
  };

  const removeTag = (tagToRemove) => {
    setTags(tags.filter((tag) => tag !== tagToRemove));
    setDirty(true);
  };

  const handleSave = () => {
    onSave({ clip_id: clip.id, title, description, tags: tags.join(", ") });
    setDirty(false);
  };

  const joinedTags = tags.join(", ");

  return (
    <div className="space-y-4">
      {(clip?.hero || clip?.map_name || clip?.game_result) && (
        <div className="flex items-center gap-2 flex-wrap">
          {clip.hero && (
            <span className="flex items-center gap-1 px-2.5 py-1 bg-blue-500/15 border border-blue-500/25 rounded-full text-xs text-blue-300">
              <Shield size={12} />
              {clip.hero}
            </span>
          )}
          {clip.map_name && (
            <span className="flex items-center gap-1 px-2.5 py-1 bg-emerald-500/15 border border-emerald-500/25 rounded-full text-xs text-emerald-300">
              <MapIcon size={12} />
              {clip.map_name}
            </span>
          )}
          {clip.game_result && (
            <span
              className={`flex items-center gap-1 px-2.5 py-1 rounded-full text-xs border ${clip.game_result === "victory" ? "bg-green-500/15 border-green-500/25 text-green-300" : clip.game_result === "defeat" ? "bg-red-500/15 border-red-500/25 text-red-300" : "bg-yellow-500/15 border-yellow-500/25 text-yellow-300"}`}
            >
              <Trophy size={12} />
              {clip.game_result}
            </span>
          )}
          <span className="text-[10px] text-slate-600 ml-1">AI-detected</span>
        </div>
      )}

      {canAutoFill && (
        <div className="flex items-center justify-between bg-emerald-500/10 border border-emerald-500/20 rounded-lg px-3 py-2">
          <span className="flex items-center gap-1.5 text-xs text-emerald-300">
            <WandSparkles size={14} />
            Auto-fill title, description & tags from your templates
          </span>
          <button
            onClick={handleAutoFill}
            disabled={autoFilling}
            className="px-2.5 py-1 bg-emerald-600 hover:bg-emerald-500 disabled:opacity-50 text-white text-xs font-medium rounded-md transition-colors flex items-center gap-1"
          >
            {autoFilling ? <LoaderCircle size={12} className="animate-spin" /> : <WandSparkles size={12} />}
            Auto-fill
          </button>
        </div>
      )}

      {hasAiSuggestions && (
        <div className="flex items-center justify-between bg-purple-500/10 border border-purple-500/20 rounded-lg px-3 py-2">
          <span className="flex items-center gap-1.5 text-xs text-purple-300">
            <Sparkles size={14} />
            AI-generated title, description & tags available
          </span>
          <button
            onClick={applyAiSuggestions}
            className="px-2.5 py-1 bg-purple-600 hover:bg-purple-500 text-white text-xs font-medium rounded-md transition-colors"
          >
            Use AI Suggestions
          </button>
        </div>
      )}

      {/* Title */}
      <div>
        <label className="flex items-center gap-2 text-sm font-medium text-slate-300 mb-1.5">
          <YoutubeIcon size={14} className="text-red-400" />
          Title
          <HelpTooltip text="This will be the video title on YouTube. Keep it catchy and under 100 characters." />
        </label>
        <div className="relative">
          <input
            type="text"
            value={title}
            onChange={(e) => {
              setTitle(e.target.value);
              setDirty(true);
            }}
            maxLength={100}
            placeholder="e.g., Ranked Kiriko Gameplay - Diamond Lobby"
            className="w-full px-3 py-2 bg-slate-800 border border-slate-700 rounded-lg text-slate-200 text-sm
              placeholder-slate-500 focus:outline-none focus:border-purple-500 focus:ring-1 focus:ring-purple-500/50
              transition-colors"
          />
          <span
            className={`absolute right-3 top-1/2 -translate-y-1/2 text-xs ${title.length > 90 ? "text-yellow-400" : "text-slate-500"}`}
          >
            {title.length}/100
          </span>
        </div>
      </div>

      {/* Description */}
      <div>
        <label className="flex items-center gap-2 text-sm font-medium text-slate-300 mb-1.5">
          <FileText size={14} className="text-blue-400" />
          Description
          <HelpTooltip text="Add context for viewers. Include links to your socials, stream schedule, etc." />
        </label>
        <textarea
          value={description}
          onChange={(e) => {
            setDescription(e.target.value);
            setDirty(true);
          }}
          maxLength={5000}
          rows={4}
          placeholder={"Check out my stream: https://twitch.tv/...\n\nOverwatch 2 ranked gameplay"}
          className="w-full px-3 py-2 bg-slate-800 border border-slate-700 rounded-lg text-slate-200 text-sm
            placeholder-slate-500 focus:outline-none focus:border-purple-500 focus:ring-1 focus:ring-purple-500/50
            transition-colors resize-y min-h-[80px]"
        />
        <div className="text-right text-xs text-slate-500 mt-1">{description.length}/5000</div>
      </div>

      {/* Tags */}
      <div>
        <label className="flex items-center gap-2 text-sm font-medium text-slate-300 mb-1.5">
          <Tag size={14} className="text-green-400" />
          Tags
          <HelpTooltip text="Tags help people find your video. Add relevant keywords like hero names, rank, map, etc." />
        </label>
        <div className="flex flex-wrap gap-1.5 mb-2">
          {tags.map((tag) => (
            <span
              key={tag}
              className="flex items-center gap-1 px-2 py-0.5 bg-purple-500/20 border border-purple-500/30 rounded-full text-xs text-purple-300"
            >
              {tag}
              <button onClick={() => removeTag(tag)} className="hover:text-purple-100 transition-colors">
                <X size={12} />
              </button>
            </span>
          ))}
        </div>
        <div className="flex gap-2">
          <input
            type="text"
            value={tagInput}
            onChange={(e) => setTagInput(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === "Enter") {
                e.preventDefault();
                addTag();
              }
            }}
            placeholder="Type a tag and press Enter"
            className="flex-1 px-3 py-1.5 bg-slate-800 border border-slate-700 rounded-lg text-slate-200 text-sm
              placeholder-slate-500 focus:outline-none focus:border-purple-500 transition-colors"
          />
          <button
            onClick={addTag}
            disabled={!tagInput.trim()}
            className="px-3 py-1.5 bg-slate-700 hover:bg-slate-600 text-slate-300 text-sm rounded-lg
              transition-colors disabled:opacity-40 disabled:cursor-not-allowed"
          >
            Add
          </button>
        </div>
        <p className="text-xs text-slate-500 mt-1">
          {tags.length}/30 tags
          {joinedTags.length > 0 && ` · ${joinedTags.length}/500 chars`}
        </p>
      </div>

      {dirty && (
        <button
          onClick={handleSave}
          disabled={saving}
          className="flex items-center gap-2 px-4 py-2 bg-purple-600 hover:bg-purple-500 text-white text-sm font-medium rounded-lg
            transition-colors disabled:opacity-50"
        >
          <Save size={16} />
          {saving ? "Saving..." : "Save Metadata"}
        </button>
      )}
    </div>
  );
}
