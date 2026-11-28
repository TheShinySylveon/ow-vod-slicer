// Inline success/error feedback shown under each settings section.
export default function StatusMessage({ message }) {
  if (!message) return null;

  return (
    <div
      className={`mt-3 text-sm px-3 py-2 rounded-lg ${message.type === "success" ? "bg-green-500/10 text-green-300 border border-green-500/20" : "bg-red-500/10 text-red-300 border border-red-500/20"}`}
    >
      {message.text}
    </div>
  );
}
