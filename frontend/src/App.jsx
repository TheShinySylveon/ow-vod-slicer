import { useState } from "react";
import { Link, Route, Routes, useLocation } from "react-router-dom";
import { ChartColumn, CircleQuestionMark, House, Menu, Power, Settings as SettingsIcon, Upload as UploadIcon, X, Zap } from "lucide-react";

import ErrorBoundary from "./components/layout/ErrorBoundary";
import NavLink from "./components/layout/NavLink";
import Onboarding, { ONBOARDED_KEY } from "./components/layout/Onboarding";
import Analytics from "./pages/Analytics";
import Clips from "./pages/Clips";
import Dashboard from "./pages/Dashboard";
import JobDetail from "./pages/JobDetail";
import NotFound from "./pages/NotFound";
import Settings from "./pages/Settings";
import Upload from "./pages/Upload";

const mobileLinkClass = (active) =>
  `flex items-center gap-2 px-4 py-2.5 rounded-lg text-sm font-medium transition-colors ${
    active ? "bg-purple-600 text-white" : "text-slate-300 hover:bg-slate-800"
  }`;

export default function App() {
  const [mobileMenuOpen, setMobileMenuOpen] = useState(false);
  const location = useLocation();
  const isActive = (path) => (path === "/" ? location.pathname === "/" : location.pathname.startsWith(path));
  const isDesktop = !!window.__TAURI__;

  const showIntroAgain = () => {
    localStorage.removeItem(ONBOARDED_KEY);
    window.location.reload();
  };

  const closeApp = async () => {
    if (!isDesktop) return;
    try {
      const { exit } = await import("@tauri-apps/plugin-process");
      await exit(0);
    } catch {
      try {
        const { getCurrentWindow } = await import("@tauri-apps/api/window");
        await getCurrentWindow().close();
      } catch {
        window.close();
      }
    }
  };

  return (
    <div className="min-h-screen bg-slate-950 flex flex-col">
      <Onboarding />

      <header className="bg-slate-900/80 backdrop-blur-md border-b border-slate-800/60 sticky top-0 z-40">
        <div className="max-w-7xl mx-auto px-4 py-2.5 flex items-center justify-between">
          <div className="flex items-center gap-4">
            <button
              onClick={() => setMobileMenuOpen(!mobileMenuOpen)}
              className="lg:hidden p-2 hover:bg-slate-800 rounded-lg transition-colors"
            >
              {mobileMenuOpen ? (
                <X className="text-slate-300" size={22} />
              ) : (
                <Menu className="text-slate-300" size={22} />
              )}
            </button>
            <Link to="/" className="flex items-center gap-2.5 group">
              <div className="w-8 h-8 bg-gradient-to-br from-purple-500 to-purple-700 rounded-lg flex items-center justify-center shadow-lg shadow-purple-500/20 group-hover:shadow-purple-500/40 transition-shadow">
                <Zap size={18} className="text-white" />
              </div>
              <span className="text-base font-bold text-slate-100 hidden sm:inline">OW VOD Slicer</span>
            </Link>
          </div>

          <nav className="hidden lg:flex items-center gap-1">
            <NavLink to="/" active={isActive("/")} icon={House} label="Dashboard" />
            <NavLink to="/upload" active={isActive("/upload")} icon={UploadIcon} label="New Upload" />
            <NavLink to="/analytics" active={isActive("/analytics")} icon={ChartColumn} label="Analytics" />
            <NavLink to="/settings" active={isActive("/settings")} icon={SettingsIcon} label="Settings" />
            <div className="w-px h-5 bg-slate-800 mx-1" />
            <button
              onClick={showIntroAgain}
              className="p-2 text-slate-500 hover:text-slate-300 hover:bg-slate-800 rounded-lg transition-colors"
              title="Show app intro again"
            >
              <CircleQuestionMark size={18} />
            </button>
            {isDesktop && (
              <>
                <div className="w-px h-5 bg-slate-800 mx-1" />
                <button
                  onClick={closeApp}
                  className="p-2 text-slate-500 hover:text-red-400 hover:bg-slate-800 rounded-lg transition-colors"
                  title="Close application"
                >
                  <Power size={18} />
                </button>
              </>
            )}
          </nav>
        </div>

        {mobileMenuOpen && (
          <nav className="lg:hidden border-t border-slate-800 px-4 py-3 space-y-1 bg-slate-900/95 backdrop-blur-md">
            <Link to="/" onClick={() => setMobileMenuOpen(false)} className={mobileLinkClass(isActive("/"))}>
              <House size={18} /> Dashboard
            </Link>
            <Link to="/upload" onClick={() => setMobileMenuOpen(false)} className={mobileLinkClass(isActive("/upload"))}>
              <UploadIcon size={18} /> New Upload
            </Link>
            <Link
              to="/analytics"
              onClick={() => setMobileMenuOpen(false)}
              className={mobileLinkClass(isActive("/analytics"))}
            >
              <ChartColumn size={18} /> Analytics
            </Link>
            <Link
              to="/settings"
              onClick={() => setMobileMenuOpen(false)}
              className={mobileLinkClass(isActive("/settings"))}
            >
              <SettingsIcon size={18} /> Settings
            </Link>
            <button
              onClick={() => {
                showIntroAgain();
                setMobileMenuOpen(false);
              }}
              className="flex items-center gap-2 px-4 py-2.5 rounded-lg text-sm text-slate-400 hover:bg-slate-800 transition-colors w-full"
            >
              <CircleQuestionMark size={18} /> Show App Intro
            </button>
            {isDesktop && (
              <button
                onClick={closeApp}
                className="flex items-center gap-2 px-4 py-2.5 rounded-lg text-sm text-red-400 hover:bg-slate-800 transition-colors w-full"
              >
                <Power size={18} /> Close App
              </button>
            )}
          </nav>
        )}
      </header>

      <main className="flex-1">
        <ErrorBoundary>
          <Routes>
            <Route path="/" element={<Dashboard />} />
            <Route path="/upload" element={<Upload />} />
            <Route path="/jobs/:id" element={<JobDetail />} />
            <Route path="/jobs/:id/clips" element={<Clips />} />
            <Route path="/analytics" element={<Analytics />} />
            <Route path="/settings" element={<Settings />} />
            <Route path="*" element={<NotFound />} />
          </Routes>
        </ErrorBoundary>
      </main>

      <footer className="border-t border-slate-800/40 py-3 text-center text-xs text-slate-600">
        <span className="text-slate-700">OW VOD Slicer</span> — Auto-slice your Overwatch streams into YouTube-ready
        clips
      </footer>
    </div>
  );
}
