import { describe, expect, it } from "vitest";
import {
  fmtBytes, fmtDuration, fmtHz, fmtMhz, fmtNullable, fmtP, fmtPpm,
  formatKathmandu, formatUtc,
} from "@/lib/format";

const ODD: Array<number | null | undefined> = [null, undefined, NaN, Infinity, -Infinity, 0, -1.5, 1e-12];

describe("formatKathmandu", () => {
  it("applies the +05:45 offset for a fixed instant", () => {
    const out = formatKathmandu("2026-01-01T00:00:00Z");
    expect(out).toContain("2026-01-01");
    expect(out).toContain("05:45:00");
    expect(out).toContain("+05:45");
  });

  it("rolls the date forward across the offset boundary", () => {
    expect(formatKathmandu("2026-01-01T20:00:00Z")).toContain("2026-01-02 01:45:00");
  });

  it("returns a dash for missing or invalid input", () => {
    expect(formatKathmandu(null)).toBe("—");
    expect(formatKathmandu(undefined)).toBe("—");
    expect(formatKathmandu("not-a-date")).toBe("—");
  });
});

describe("formatUtc", () => {
  it("renders a stable UTC string", () => {
    expect(formatUtc("2026-01-01T00:00:00.000Z")).toBe("2026-01-01 00:00:00 UTC");
    expect(formatUtc(null)).toBe("—");
  });
});

describe("numeric formatters", () => {
  it("fmtNullable never emits NaN or undefined", () => {
    for (const v of ODD) {
      const out = fmtNullable(v);
      expect(out).not.toMatch(/NaN|undefined/);
    }
    expect(fmtNullable(null)).toBe("—");
    expect(fmtNullable(undefined)).toBe("—");
    expect(fmtNullable(NaN)).toBe("—");
    expect(fmtNullable(Infinity)).toBe("—");
    expect(fmtNullable(1.23456, 2)).toBe("1.23");
  });

  it("formats Hz, mHz, ppm, bytes and durations", () => {
    expect(fmtHz(50.0123, 4)).toBe("50.0123 Hz");
    expect(fmtHz(null)).toBe("—");
    expect(fmtMhz(0.02)).toBe("20.0 mHz");
    expect(fmtMhz(null)).toBe("—");
    expect(fmtPpm(10)).toBe("10.0 ppm");
    expect(fmtBytes(200)).toBe("200 B");
    expect(fmtBytes(1024)).toBe("1.0 KB");
    expect(fmtDuration(0)).toBe("0:00");
    expect(fmtDuration(65)).toBe("1:05");
    expect(fmtDuration(3661)).toBe("1:01:01");
    expect(fmtDuration(null)).toBe("—");
  });

  it("shows the permutation resolution floor for p-values", () => {
    expect(fmtP(1 / 501, 500)).toBe("< 1/501");
    expect(fmtP(0.5, 500)).toBe("0.5000");
    expect(fmtP(0)).toBe("< 1e-6");
    expect(fmtP(null)).toBe("—");
    expect(fmtP(0.00002)).toBe("2.00e-5");
  });

  it("no formatter ever prints NaN or undefined for odd inputs", () => {
    const fns = [fmtHz, fmtMhz, fmtPpm, fmtBytes, fmtDuration, fmtP, fmtNullable];
    for (const fn of fns) {
      for (const v of ODD) {
        expect(fn(v)).not.toMatch(/NaN|undefined/);
      }
    }
  });
});
