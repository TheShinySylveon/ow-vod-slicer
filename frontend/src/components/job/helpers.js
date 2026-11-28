/** Per-game color palette (cycled by clip index). */
export const CLIP_COLORS = [
  { bg: "bg-indigo-600", border: "border-indigo-500", text: "text-indigo-300", ring: "ring-indigo-500" },
  { bg: "bg-cyan-600", border: "border-cyan-500", text: "text-cyan-300", ring: "ring-cyan-500" },
  { bg: "bg-lime-600", border: "border-lime-500", text: "text-lime-300", ring: "ring-lime-500" },
  { bg: "bg-rose-600", border: "border-rose-500", text: "text-rose-300", ring: "ring-rose-500" },
  { bg: "bg-amber-600", border: "border-amber-500", text: "text-amber-300", ring: "ring-amber-500" },
  { bg: "bg-emerald-600", border: "border-emerald-500", text: "text-emerald-300", ring: "ring-emerald-500" },
  { bg: "bg-fuchsia-600", border: "border-fuchsia-500", text: "text-fuchsia-300", ring: "ring-fuchsia-500" },
  { bg: "bg-teal-600", border: "border-teal-500", text: "text-teal-300", ring: "ring-teal-500" },
];

/** Game-state options for misclassification feedback. */
export const GAME_STATE_OPTIONS = [
  { value: "gameplay", label: "Gameplay" },
  { value: "replay", label: "Replay / VOD Review" },
  { value: "hero_select", label: "Hero Select" },
  { value: "map_vote", label: "Map Vote" },
  { value: "hero_ban", label: "Hero Ban" },
  { value: "victory", label: "Victory" },
  { value: "defeat", label: "Defeat" },
  { value: "draw", label: "Draw" },
  { value: "potg", label: "Play of the Game" },
  { value: "stats_screen", label: "Stats Screen" },
  { value: "endorsement", label: "Endorsement" },
  { value: "cards", label: "Cards" },
  { value: "main_menu", label: "Main Menu" },
  { value: "queue", label: "Queue" },
  { value: "practice_range", label: "Practice Range" },
  { value: "loading_screen", label: "Loading Screen" },
  { value: "waiting", label: "Waiting in Spawn" },
  { value: "other", label: "Other" },
];

/** Detection pipeline phases reported by the progress endpoint. */
export const DETECTION_PHASES = {
  unknown: { icon: "⏳", color: "yellow", order: 0, label: "Starting up..." },
  extracting: { icon: "🎬", color: "blue", order: 1, label: "Extracting Frames" },
  scene_detect: { icon: "🔍", color: "blue", order: 1, label: "Scanning Scenes" },
  classifying: { icon: "🤖", color: "purple", order: 2, label: "AI Classification" },
  assembling: { icon: "🧩", color: "cyan", order: 3, label: "Assembling Games" },
  refining: { icon: "🎯", color: "emerald", order: 4, label: "Refining Boundaries" },
  complete: { icon: "✅", color: "green", order: 5, label: "Complete" },
};

/** Phases shown as steps in the detection progress list (in order). */
export const DETECTION_STEPS = ["extracting", "classifying", "assembling", "refining"];
