import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import { BrowserRouter } from "react-router-dom";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { setBackendPort } from "./api/client";
import { ToastProvider } from "./components/Toast";
import App from "./App";
import "./index.css";

const queryClient = new QueryClient({
  defaultOptions: { queries: { staleTime: 1000 * 60 * 5, retry: 1 } },
});

/**
 * In the desktop app, ask the Tauri shell which port the Python backend got,
 * point the API client at it, and log when /health starts answering.
 * The health wait runs in the background; rendering doesn't block on it
 * (the shell's api_request retries while the backend boots).
 */
async function discoverBackend() {
  if (!window.__TAURI__?.core?.invoke) return;
  try {
    const url = await window.__TAURI__.core.invoke("get_backend_url");
    const port = new URL(url).port;
    setBackendPort(port);
    console.log(`[Tauri] Backend port set: ${port}`);
    (async () => {
      for (let i = 0; i < 30; i++) {
        try {
          if ((await fetch(`${url}/health`)).ok) {
            console.log(`[Tauri] Backend ready (${i}s)`);
            return;
          }
        } catch {
          /* not up yet */
        }
        await new Promise((r) => setTimeout(r, 1000));
      }
      console.warn("[Tauri] Backend health check timed out");
    })();
  } catch (err) {
    console.warn("[Tauri] Failed to discover backend:", err);
  }
}

discoverBackend().then(() => {
  createRoot(document.getElementById("root")).render(
    <StrictMode>
      <QueryClientProvider client={queryClient}>
        <BrowserRouter>
          <ToastProvider>
            <App />
          </ToastProvider>
        </BrowserRouter>
      </QueryClientProvider>
    </StrictMode>,
  );
});
