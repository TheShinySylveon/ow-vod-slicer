/** localStorage key remembering the last uploaded outro ({ name, url, date }). */
export const OUTRO_STORAGE_KEY = "ow-vod-slicer-outro-url";

/** Rough human-readable upload time estimate, assuming ~50 Mbps. */
export function estimateUploadTime(bytes) {
  const seconds = (bytes * 8) / (50 * 1e6);
  if (seconds < 60) return "under a minute";
  const minutes = Math.ceil(seconds / 60);
  return minutes < 60 ? `about ${minutes} min` : `about ${Math.floor(minutes / 60)}h ${minutes % 60}m`;
}
