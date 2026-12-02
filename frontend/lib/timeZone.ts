// The claim is carried as UTC everywhere; these helpers only convert what the
// examiner types in the selected zone. Asia/Kathmandu is a fixed UTC+05:45.
export type ClaimZone = "npt" | "utc";

export const NPT_OFFSET_MIN = 345;

/** "YYYY-MM-DDTHH:mm" entered in `zone` → ISO UTC, or null when incomplete. */
export function zoneInputToUtc(local: string, zone: ClaimZone): string | null {
  const m = /^(\d{4})-(\d{2})-(\d{2})T(\d{2}):(\d{2})(?::(\d{2}))?$/.exec(local.trim());
  if (!m) return null;
  const wall = Date.UTC(
    Number(m[1]), Number(m[2]) - 1, Number(m[3]),
    Number(m[4]), Number(m[5]), Number(m[6] ?? 0),
  );
  if (Number.isNaN(wall)) return null;
  const offset = zone === "npt" ? NPT_OFFSET_MIN : 0;
  return new Date(wall - offset * 60_000).toISOString();
}

/** ISO UTC → the "YYYY-MM-DDTHH:mm" that a datetime-local input shows in `zone`. */
export function utcToZoneInput(iso: string | null | undefined, zone: ClaimZone): string {
  if (!iso) return "";
  const ms = new Date(iso).getTime();
  if (Number.isNaN(ms)) return "";
  const offset = zone === "npt" ? NPT_OFFSET_MIN : 0;
  return new Date(ms + offset * 60_000).toISOString().slice(0, 16);
}

/** Add a recording length to a start instant. */
export function addSeconds(iso: string, seconds: number): string {
  return new Date(new Date(iso).getTime() + seconds * 1000).toISOString();
}
