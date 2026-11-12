import { act, renderHook } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { dictionaries, setLang, useT, type TKey } from "@/lib/i18n";

const enKeys = Object.keys(dictionaries.en).sort();
const neKeys = Object.keys(dictionaries.ne).sort();

describe("i18n dictionaries", () => {
  it("has identical key sets in both languages", () => {
    expect(neKeys).toEqual(enKeys);
  });

  it("has a non-empty string for every key in both languages", () => {
    for (const key of enKeys) {
      const k = key as TKey;
      expect(typeof dictionaries.en[k]).toBe("string");
      expect(typeof dictionaries.ne[k]).toBe("string");
      expect(dictionaries.en[k].trim().length).toBeGreaterThan(0);
      expect(dictionaries.ne[k].trim().length).toBeGreaterThan(0);
    }
  });

  it("never uses the words fake or authentic", () => {
    for (const key of enKeys) {
      const k = key as TKey;
      expect(dictionaries.en[k]).not.toMatch(/fake|authentic/i);
      expect(dictionaries.ne[k]).not.toMatch(/fake|authentic/i);
    }
  });

  it("uses the exact required Nepali strings", () => {
    const required: Array<[TKey, string]> = [
      ["status.CONSISTENT_WITH_CLAIMED_INTERVAL", "दावी गरिएको समयसँग मेल खाने"],
      ["status.INCONSISTENT_WITH_CLAIMED_INTERVAL", "दावी गरिएको समयसँग बेमेल"],
      ["status.EDIT_INDICATORS", "सम्पादनका संकेतहरू"],
      ["status.INCONCLUSIVE", "निष्कर्षविहीन (अपर्याप्त प्रमाण)"],
      ["status.TECHNICAL_FAILURE", "प्राविधिक विफलता"],
      ["dataKind.synthetic", "सिंथेटिक"],
      ["dataKind.measured", "मापन गरिएको"],
      ["dataKind.live", "प्रत्यक्ष"],
      ["dataKind.placeholder", "प्लेसहोल्डर"],
      ["common.localOffline", "स्थानीय / अफलाइन"],
    ];
    for (const [key, value] of required) {
      expect(dictionaries.ne[key]).toBe(value);
    }
  });

  it("covers all five statuses and all four data kinds", () => {
    for (const s of [
      "CONSISTENT_WITH_CLAIMED_INTERVAL", "INCONSISTENT_WITH_CLAIMED_INTERVAL",
      "EDIT_INDICATORS", "INCONCLUSIVE", "TECHNICAL_FAILURE",
    ]) {
      expect(enKeys).toContain(`status.${s}`);
    }
    for (const k of ["live", "measured", "synthetic", "placeholder"]) {
      expect(enKeys).toContain(`dataKind.${k}`);
    }
  });
});

describe("useT", () => {
  it("defaults to English and switches to Nepali via localStorage", () => {
    const { result } = renderHook(() => useT());
    expect(result.current.lang).toBe("en");
    expect(result.current.t("common.localOffline")).toBe("LOCAL / OFFLINE");

    act(() => setLang("ne"));
    expect(result.current.lang).toBe("ne");
    expect(result.current.t("common.localOffline")).toBe("स्थानीय / अफलाइन");
    expect(window.localStorage.getItem("samay.lang")).toBe("ne");

    act(() => setLang("en"));
    expect(result.current.lang).toBe("en");
  });
});
