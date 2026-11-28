const VARIANT_CLASSES = {
  info: "bg-blue-500/10 border-blue-500/20 text-blue-300/80",
  warning: "bg-yellow-500/10 border-yellow-500/20 text-yellow-300/80",
  success: "bg-green-500/10 border-green-500/20 text-green-300/80",
};

/** Colored note box used in the YouTube setup guide. */
export default function GuideCallout({ children, variant = "info" }) {
  return <div className={`text-sm rounded-xl p-3 border ${VARIANT_CLASSES[variant]}`}>{children}</div>;
}
