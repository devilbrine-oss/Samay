// Bundled fonts. No network fetch at runtime: next/font/local copies each
// file into the build, and the Devanagari face carries the Nepali interface.
import localFont from "next/font/local";

export const plexSans = localFont({
  src: [{ path: "../public/fonts/ibm-plex-sans-latin.woff2", weight: "400 600", style: "normal" }],
  variable: "--font-plex-sans",
  display: "swap",
  fallback: ["ui-sans-serif", "system-ui", "sans-serif"],
});

export const plexMono = localFont({
  src: [
    { path: "../public/fonts/ibm-plex-mono-latin-400.woff2", weight: "400", style: "normal" },
    { path: "../public/fonts/ibm-plex-mono-latin-500.woff2", weight: "500", style: "normal" },
  ],
  variable: "--font-plex-mono",
  display: "swap",
  fallback: ["ui-monospace", "SFMono-Regular", "Menlo", "monospace"],
});

export const notoSansDevanagari = localFont({
  src: [{ path: "../public/fonts/noto-sans-devanagari.woff2", weight: "400 600", style: "normal" }],
  variable: "--font-noto-devanagari",
  display: "swap",
  fallback: ["ui-sans-serif", "system-ui", "sans-serif"],
});
