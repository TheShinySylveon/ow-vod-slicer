import { createContext, useCallback, useContext, useMemo, useState } from "react";
import { CircleAlert, CircleCheckBig, Info, TriangleAlert, X } from "lucide-react";

const ToastContext = createContext(null);
let nextId = 0;

const ICONS = { success: CircleCheckBig, error: CircleAlert, info: Info, warning: TriangleAlert };
const STYLES = {
  success: "bg-green-900/90 border-green-500/50 text-green-100",
  error: "bg-red-900/90 border-red-500/50 text-red-100",
  info: "bg-blue-900/90 border-blue-500/50 text-blue-100",
  warning: "bg-yellow-900/90 border-yellow-500/50 text-yellow-100",
};

function ToastItem({ toast, onRemove }) {
  const Icon = ICONS[toast.type] || Info;
  return (
    <div
      className={`flex items-start gap-3 px-4 py-3 rounded-lg border shadow-lg backdrop-blur-sm max-w-sm
        ${STYLES[toast.type] || STYLES.info}
        ${toast.exiting ? "animate-slide-out-right" : "animate-slide-in-right"}`}
    >
      <Icon size={20} className="shrink-0 mt-0.5" />
      <p className="text-sm flex-1">{toast.message}</p>
      <button onClick={() => onRemove(toast.id)} className="shrink-0 hover:opacity-70 transition-opacity">
        <X size={16} />
      </button>
    </div>
  );
}

export function ToastProvider({ children }) {
  const [toasts, setToasts] = useState([]);

  const add = useCallback((message, type = "info", duration = 5000) => {
    const id = ++nextId;
    setToasts((list) => [...list, { id, message, type, exiting: false }]);
    if (duration > 0) {
      setTimeout(() => {
        setToasts((list) => list.map((t) => (t.id === id ? { ...t, exiting: true } : t)));
        setTimeout(() => setToasts((list) => list.filter((t) => t.id !== id)), 300);
      }, duration);
    }
    return id;
  }, []);

  const remove = useCallback((id) => {
    setToasts((list) => list.map((t) => (t.id === id ? { ...t, exiting: true } : t)));
    setTimeout(() => setToasts((list) => list.filter((t) => t.id !== id)), 300);
  }, []);

  const api = useMemo(
    () => ({
      success: (msg, d) => add(msg, "success", d),
      error: (msg, d) => add(msg, "error", d ?? 8000),
      info: (msg, d) => add(msg, "info", d),
      warning: (msg, d) => add(msg, "warning", d),
    }),
    [add],
  );

  return (
    <ToastContext.Provider value={api}>
      {children}
      <div className="fixed bottom-4 right-4 z-50 flex flex-col gap-2">
        {toasts.map((t) => (
          <ToastItem key={t.id} toast={t} onRemove={remove} />
        ))}
      </div>
    </ToastContext.Provider>
  );
}

export function useToast() {
  const ctx = useContext(ToastContext);
  if (!ctx) throw new Error("useToast must be used within ToastProvider");
  return ctx;
}
