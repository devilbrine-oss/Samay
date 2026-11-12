import "@testing-library/jest-dom/vitest";
import { cleanup } from "@testing-library/react";
import { afterEach, vi } from "vitest";

// Deterministic defaults, applied before any test module is imported.
process.env.NEXT_PUBLIC_USE_MOCKS = "0";
process.env.NEXT_PUBLIC_BACKEND_MODE = "standalone";
process.env.NEXT_PUBLIC_API_BASE = "http://localhost:8000";

afterEach(() => {
  cleanup();
  vi.useRealTimers();
  vi.unstubAllEnvs();
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
  window.localStorage.clear();
  window.history.replaceState(null, "", "/");
});
