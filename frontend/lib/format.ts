// Number/time formatting. Never print NaN/undefined — use fmtNullable / "—".
const DASH = "—";

function isNum(x: number | null | undefined): x is number {
  return typeof x === "number" && Number.isFinite(x);
}

export function fmtNullable(x: number | null | undefined, digits = 3): string {
  return isNum(x) ? x.toFixed(digits) : DASH;
}

export function formatUtc(iso: string | null | undefined): string {
  if (!iso) return DASH;
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return DASH;
  return d.toISOString().replace("T", " ").replace(/\.\d{3}Z$/, " UTC");
}

export function formatKathmandu(iso: string | null | undefined): string {
  if (!iso) return DASH;
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return DASH;
  // Asia/Kathmandu is UTC+05:45 (no DST).
  const parts = new Intl.DateTimeFormat("en-GB", {
    timeZone: "Asia/Kathmandu",
    year: "numeric",
    month: "2-digit",
    day: "2-digit",
    hour: "2-digit",
    minute: "2-digit",
    second: "2-digit",
    hour12: false,
  }).formatToParts(d);
  const get = (t: string): string => parts.find((p) => p.type === t)?.value ?? "";
  return `${get("year")}-${get("month")}-${get("day")} ${get("hour")}:${get("minute")}:${get("second")} NPT (+05:45)`;
}

export function fmtHz(x: number | null | undefined, digits = 4): string {
  return isNum(x) ? `${x.toFixed(digits)} Hz` : DASH;
}

export function fmtMhz(x: number | null | undefined, digits = 1): string {
  return isNum(x) ? `${(x * 1000).toFixed(digits)} mHz` : DASH;
}

export function fmtDuration(s: number | null | undefined): string {
  if (!isNum(s)) return DASH;
  const total = Math.round(s);
  const h = Math.floor(total / 3600);
  const m = Math.floor((total % 3600) / 60);
  const sec = total % 60;
  const pad = (n: number): string => String(n).padStart(2, "0");
  return h > 0 ? `${h}:${pad(m)}:${pad(sec)}` : `${m}:${pad(sec)}`;
}

// Permutation p-value: at the resolution floor show "< 1/(M+1)".
export function fmtP(p: number | null | undefined, m?: number): string {
  if (!isNum(p)) return DASH;
  if (isNum(m) && m > 0) {
    const floor = 1 / (m + 1);
    if (p <= floor) return `< 1/${m + 1}`;
  }
  if (p === 0) return "< 1e-6";
  if (p < 1e-4) return p.toExponential(2);
  return p.toFixed(4);
}

export function fmtBytes(n: number | null | undefined): string {
  if (!isNum(n)) return DASH;
  if (n < 1024) return `${n} B`;
  if (n < 1024 * 1024) return `${(n / 1024).toFixed(1)} KB`;
  return `${(n / (1024 * 1024)).toFixed(1)} MB`;
}

export function fmtPpm(x: number | null | undefined, digits = 1): string {
  return isNum(x) ? `${x.toFixed(digits)} ppm` : DASH;
}
