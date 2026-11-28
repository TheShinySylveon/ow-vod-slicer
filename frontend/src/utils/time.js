/** Seconds → "HH:MM:SS". */
export const formatTime = (seconds) => {
  if (seconds == null || isNaN(seconds)) return "00:00:00";
  const h = Math.floor(seconds / 3600);
  const m = Math.floor((seconds % 3600) / 60);
  const s = Math.floor(seconds % 60);
  return `${h.toString().padStart(2, "0")}:${m.toString().padStart(2, "0")}:${s.toString().padStart(2, "0")}`;
};

/** Seconds → "HH:MM:SS.s" (tenths). */
export const formatTimePrecise = (seconds) => {
  if (seconds == null || isNaN(seconds)) return "00:00:00.0";
  const h = Math.floor(seconds / 3600);
  const m = Math.floor((seconds % 3600) / 60);
  const s = seconds % 60;
  return `${h.toString().padStart(2, "0")}:${m.toString().padStart(2, "0")}:${s.toFixed(1).padStart(4, "0")}`;
};

/** Seconds → "M:SS" (or "--"). */
export const formatDuration = (seconds) =>
  seconds == null || isNaN(seconds)
    ? "--"
    : `${Math.floor(seconds / 60)}:${Math.floor(seconds % 60)
        .toString()
        .padStart(2, "0")}`;

/** Bytes → "1.2 GB". */
export const formatBytes = (bytes) => {
  if (!bytes) return "0 B";
  const units = ["B", "KB", "MB", "GB"];
  let i = 0;
  let value = bytes;
  while (value >= 1024 && i < units.length - 1) {
    value /= 1024;
    i++;
  }
  return `${value.toFixed(i > 1 ? 1 : 0)} ${units[i]}`;
};

/** "HH:MM:SS" | "MM:SS" | "SS" → seconds, or null if invalid. */
export const parseTimestamp = (text) => {
  if (!text || typeof text !== "string") return null;
  const trimmed = text.trim();
  const parts = trimmed.split(":");
  let result = null;
  if (parts.length === 3) {
    const [h, m, s] = parts.map(Number);
    if (!isNaN(h) && !isNaN(m) && !isNaN(s)) result = h * 3600 + m * 60 + s;
  } else if (parts.length === 2) {
    const [m, s] = parts.map(Number);
    if (!isNaN(m) && !isNaN(s)) result = m * 60 + s;
  } else if (parts.length === 1) {
    const n = Number(trimmed);
    if (!isNaN(n)) result = n;
  }
  return result !== null && result >= 0 ? result : null;
};
