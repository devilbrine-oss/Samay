import "@testing-library/jest-dom/vitest";
import { cleanup } from "@testing-library/react";
import { afterEach, vi } from "vitest";

// Node >= 25 is not supported by this jsdom release and leaves
// window.localStorage/sessionStorage undefined. Install an in-memory
// implementation so application code (not the tests) stays unchanged.
class MemoryStorage {
  private store = new Map<string, string>();

  get length(): number {
    return this.store.size;
  }

  clear(): void {
    this.store.clear();
  }

  getItem(key: string): string | null {
    return this.store.has(key) ? (this.store.get(key) as string) : null;
  }

  key(index: number): string | null {
    return Array.from(this.store.keys())[index] ?? null;
  }

  removeItem(key: string): void {
    this.store.delete(key);
  }

  setItem(key: string, value: string): void {
    this.store.set(String(key), String(value));
  }
}

function ensureStorage(name: "localStorage" | "sessionStorage"): void {
  const target = typeof window !== "undefined" ? window : globalThis;
  try {
    const existing = (target as unknown as Record<string, unknown>)[name];
    if (existing && typeof (existing as Storage).setItem === "function") return;
  } catch {
    // Accessing the property threw (older Node/jsdom combination): replace it.
  }
  const storage = new MemoryStorage();
  Object.defineProperty(target, name, { value: storage, configurable: true, writable: false });
  if (target !== globalThis && !(name in globalThis)) {
    Object.defineProperty(globalThis, name, { value: storage, configurable: true, writable: false });
  }
}

ensureStorage("localStorage");
ensureStorage("sessionStorage");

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
