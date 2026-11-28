export function timeAgo(dateLike) {
  const date = new Date(dateLike);
  const seconds = Math.floor((new Date() - date) / 1000);
  if (seconds < 60) return "just now";
  const minutes = Math.floor(seconds / 60);
  if (minutes < 60) return `${minutes}m ago`;
  const hours = Math.floor(minutes / 60);
  if (hours < 24) return `${hours}h ago`;
  const days = Math.floor(hours / 24);
  return days < 7 ? `${days}d ago` : date.toLocaleDateString();
}

export function statusDescription(status) {
  return (
    {
      uploading: "Uploading...",
      detecting: "Finding games...",
      review: "Ready to review",
      processing: "Slicing clips...",
      done: "Clips ready",
      error: "Something went wrong",
    }[status] || status
  );
}
