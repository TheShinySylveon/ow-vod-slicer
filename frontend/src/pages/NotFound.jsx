import { useNavigate } from "react-router-dom";
import { CircleAlert } from "lucide-react";

export default function NotFound() {
  const navigate = useNavigate();

  return (
    <div className="min-h-screen bg-slate-950 flex items-center justify-center">
      <div className="max-w-md mx-auto px-4 text-center">
        <div className="mb-4 flex justify-center">
          <CircleAlert className="text-red-400" size={64} />
        </div>
        <h1 className="text-4xl font-bold text-slate-100 mb-2">404</h1>
        <h2 className="text-2xl font-semibold text-slate-300 mb-4">Page Not Found</h2>
        <p className="text-slate-400 mb-8">
          The page you are looking for does not exist. Please check the URL or go back to the dashboard.
        </p>
        <button onClick={() => navigate("/")} className="btn-primary">
          Back to Dashboard
        </button>
      </div>
    </div>
  );
}
