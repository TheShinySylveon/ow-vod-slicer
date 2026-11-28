// Shared UI primitives: status badge, skeletons, confirm dialog, empty state.
import { TriangleAlert } from "lucide-react";

const STATUS_STYLES = {
  uploading: {
    bg: "bg-blue-500/15",
    border: "border-blue-500/20",
    text: "text-blue-300",
    dot: "bg-blue-400",
    label: "Uploading",
  },
  detecting: {
    bg: "bg-yellow-500/15",
    border: "border-yellow-500/20",
    text: "text-yellow-300",
    dot: "bg-yellow-400 animate-pulse",
    label: "Detecting",
  },
  review: {
    bg: "bg-purple-500/15",
    border: "border-purple-500/20",
    text: "text-purple-300",
    dot: "bg-purple-400",
    label: "Review",
  },
  processing: {
    bg: "bg-orange-500/15",
    border: "border-orange-500/20",
    text: "text-orange-300",
    dot: "bg-orange-400 animate-pulse",
    label: "Processing",
  },
  done: {
    bg: "bg-green-500/15",
    border: "border-green-500/20",
    text: "text-green-300",
    dot: "bg-green-400",
    label: "Ready",
  },
  error: {
    bg: "bg-red-500/15",
    border: "border-red-500/20",
    text: "text-red-300",
    dot: "bg-red-400",
    label: "Error",
  },
};

export function StatusBadge({ status }) {
  const s = STATUS_STYLES[status] || STATUS_STYLES.uploading;
  return (
    <span
      className={`inline-flex items-center gap-1.5 px-2.5 py-0.5 rounded-full text-xs font-medium border ${s.bg} ${s.border} ${s.text}`}
    >
      <span className={`w-1.5 h-1.5 rounded-full ${s.dot}`} />
      {s.label}
    </span>
  );
}

export function Skeleton({ className = "" }) {
  return <div className={`animate-pulse bg-slate-800 rounded-lg ${className}`} />;
}

export function CardSkeleton() {
  return (
    <div className="bg-slate-900 border border-slate-800 rounded-xl p-4 space-y-3">
      <Skeleton className="h-40 w-full" />
      <Skeleton className="h-5 w-3/4" />
      <Skeleton className="h-4 w-1/2" />
    </div>
  );
}

function SkeletonRow({ bordered }) {
  return (
    <div className={`flex gap-4 px-4 py-3${bordered ? " border-t border-slate-800" : ""}`}>
      <Skeleton className="h-4 w-1/4" />
      <Skeleton className="h-4 w-1/6" />
      <Skeleton className="h-4 w-1/5" />
      <Skeleton className="h-4 w-1/6" />
    </div>
  );
}

export function TableSkeleton({ rows = 5 }) {
  return (
    <div className="space-y-2">
      <SkeletonRow />
      {Array.from({ length: rows }).map((_, i) => (
        <SkeletonRow key={i} bordered />
      ))}
    </div>
  );
}

const DIALOG_ICON = {
  danger: "bg-red-500/15 text-red-400",
  warning: "bg-yellow-500/15 text-yellow-400",
  primary: "bg-purple-500/15 text-purple-400",
};
const DIALOG_BUTTON = {
  danger: "bg-red-600 hover:bg-red-500",
  warning: "bg-yellow-600 hover:bg-yellow-500",
  primary: "bg-purple-600 hover:bg-purple-500",
};

export function ConfirmDialog({
  open,
  title,
  message,
  confirmLabel = "Confirm",
  cancelLabel = "Cancel",
  variant = "danger",
  onConfirm,
  onCancel,
}) {
  if (!open) return null;
  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/60 backdrop-blur-sm p-4">
      <div className="bg-slate-900 border border-slate-700/60 rounded-2xl shadow-2xl max-w-sm w-full">
        <div className="p-6 text-center">
          <div
            className={`w-12 h-12 ${DIALOG_ICON[variant]} rounded-full flex items-center justify-center mx-auto mb-4`}
          >
            <TriangleAlert size={22} />
          </div>
          <h3 className="text-base font-semibold text-slate-100 mb-1.5">{title}</h3>
          <p className="text-sm text-slate-400 leading-relaxed">{message}</p>
        </div>
        <div className="flex gap-2 px-6 pb-6">
          <button
            onClick={onCancel}
            className="flex-1 px-4 py-2.5 text-sm font-medium text-slate-300 bg-slate-800 hover:bg-slate-700 rounded-lg transition-colors"
          >
            {cancelLabel}
          </button>
          <button
            onClick={onConfirm}
            className={`flex-1 px-4 py-2.5 text-sm font-medium text-white rounded-lg transition-colors ${DIALOG_BUTTON[variant]}`}
          >
            {confirmLabel}
          </button>
        </div>
      </div>
    </div>
  );
}

export function EmptyState({ icon: Icon, title, description, action }) {
  return (
    <div className="flex flex-col items-center justify-center py-20 px-4 text-center">
      {Icon && (
        <div className="w-16 h-16 bg-slate-800/60 rounded-2xl flex items-center justify-center mb-5 border border-slate-700/30">
          <Icon size={28} className="text-slate-500" />
        </div>
      )}
      <h3 className="text-lg font-semibold text-slate-200 mb-1.5">{title}</h3>
      {description && <p className="text-sm text-slate-500 max-w-sm mb-6 leading-relaxed">{description}</p>}
      {action}
    </div>
  );
}
