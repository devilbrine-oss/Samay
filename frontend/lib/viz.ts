// Shared chart palette + small numeric helpers for the science pages.
// Mirrors the CSS token values in app/globals.css so charts read as part of the
// printed report. Ordinary series stay in ink, teal, graphite and plum; red,
// green and ochre are reserved for status meaning (bad, ok, warn).

export const VIZ = {
  // Primary / audio line.
  cyan: "#1E3A5F",
  // Reference / grid line.
  blue: "#2A7F7A",
  green: "#2F7D4F",
  amber: "#9A6208",
  red: "#B3382C",
  ink: "#22201C",
  violet: "#7A4B8C",
  pink: "#8A4B62",
  teal: "#2A7F7A",
  graphite: "#5B5B5B",
  plum: "#7A4B8C",
  wave: "#8FA3B8",
  vermilion: "#D9561F",
  grid: "#E4DFD2",
  zero: "#CFC8B6",
  muted: "#6B665B",
  panel: "#FBF9F4",
} as const;

/** Paper-to-ink ramp for the spectrogram, low dB to high dB. */
export const SPECTROGRAM_SCALE: Array<[number, string]> = [
  [0, "#F4F1EA"],
  [0.5, "#A9BFD4"],
  [1, "#1E3A5F"],
];

export const HARMONIC_COLOURS: Record<number, string> = {
  1: "#3A3A3A",
  2: VIZ.cyan,
  3: VIZ.teal,
  4: VIZ.plum,
};

export const DETECTOR_COLOURS: Record<string, string> = {
  frequency_jump: VIZ.red,
  cusum: VIZ.amber,
  phase: VIZ.cyan,
  time_scale: VIZ.teal,
};

export function alpha(hex: string, a: number): string {
  const h = hex.replace("#", "");
  const r = parseInt(h.slice(0, 2), 16);
  const g = parseInt(h.slice(2, 4), 16);
  const b = parseInt(h.slice(4, 6), 16);
  return `rgba(${r}, ${g}, ${b}, ${a})`;
}

/** Contiguous true runs in a boolean mask, inclusive indices. */
export function runs(mask: readonly boolean[]): Array<{ start: number; end: number }> {
  const out: Array<{ start: number; end: number }> = [];
  let i = 0;
  while (i < mask.length) {
    if (!mask[i]) {
      i += 1;
      continue;
    }
    const start = i;
    while (i < mask.length && mask[i]) i += 1;
    out.push({ start, end: i - 1 });
  }
  return out;
}

/** Root-sum-square. */
export function rss(values: readonly number[]): number {
  return Math.sqrt(values.reduce((s, v) => s + v * v, 0));
}

export function meanStd(values: readonly number[]): { mean: number; std: number } {
  if (values.length === 0) return { mean: 0, std: 1 };
  const mean = values.reduce((s, v) => s + v, 0) / values.length;
  const variance = values.reduce((s, v) => s + (v - mean) ** 2, 0) / values.length;
  return { mean, std: Math.sqrt(variance) || 1 };
}

/** Contiguous region within `tol` of the global peak (nulls break the run). */
export function peakBand(
  lags: readonly number[],
  rho: readonly (number | null)[],
  tol = 0.05,
): { x0: number; x1: number } | null {
  let best = -1;
  let bestVal = -Infinity;
  rho.forEach((r, i) => {
    if (r !== null && Number.isFinite(r) && r > bestVal) {
      bestVal = r;
      best = i;
    }
  });
  if (best < 0) return null;
  let lo = best;
  let hi = best;
  while (lo > 0) {
    const v = rho[lo - 1];
    if (v === null || v < bestVal - tol) break;
    lo -= 1;
  }
  while (hi < rho.length - 1) {
    const v = rho[hi + 1];
    if (v === null || v < bestVal - tol) break;
    hi += 1;
  }
  return { x0: lags[lo], x1: lags[hi] };
}

/** SVG path for a sparkline, breaking the pen at nulls. */
export function sparklinePath(
  values: readonly (number | null)[],
  width = 640,
  height = 160,
): string {
  const valid = values.filter((v): v is number => v !== null && Number.isFinite(v));
  if (valid.length === 0) return "";
  const min = Math.min(...valid);
  const max = Math.max(...valid);
  const span = max - min || 1;
  let d = "";
  let pen = false;
  values.forEach((v, i) => {
    if (v === null || !Number.isFinite(v)) {
      pen = false;
      return;
    }
    const x = (i / Math.max(1, values.length - 1)) * width;
    const y = height - ((v - min) / span) * height;
    d += `${pen ? "L" : "M"}${x.toFixed(1)},${y.toFixed(1)} `;
    pen = true;
  });
  return d.trim();
}
