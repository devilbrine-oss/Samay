import type { TKey } from "@/lib/i18n";
import { ApiError } from "@/lib/api";

export interface DescribedError {
  /** Dictionary key for the one-sentence, plain-language message. */
  key: TKey;
  /** Raw code and status, shown only inside Technical details. */
  technical: string;
}

const BY_CODE: Record<string, TKey> = {
  CONSENT_REQUIRED: "errors.consent",
  DECODE_FAILURE: "errors.decode",
  INVALID_INPUT: "errors.invalid",
  VALIDATION_ERROR: "errors.invalid",
  PATH_NOT_ALLOWED: "errors.path",
  DEVICE_TIMEOUT: "errors.timeout",
  SESSION_ACTIVE: "errors.sessionActive",
  NO_ACTIVE_SESSION: "errors.noSession",
  REPORT_NOT_READY: "errors.reportNotReady",
  AUDIO_EMPTY: "errors.audioEmpty",
  INTERNAL_ERROR: "errors.internal",
  NETWORK: "errors.offline",
};

const BY_STATUS: Record<number, TKey> = {
  413: "errors.tooLarge",
  422: "errors.invalid",
  504: "errors.timeout",
};

/**
 * The console formats failures as "CODE: message", so a string is parsed back
 * into its code before the sentence is chosen. Unknown codes fall back to the
 * engine message so nothing is ever swallowed.
 */
export function describeError(error: unknown): DescribedError | null {
  if (error === null || error === undefined) return null;

  if (error instanceof ApiError) {
    const key =
      BY_CODE[error.code] ?? BY_STATUS[error.status] ??
      (error.status === 0 || error.code === "NETWORK" ? "errors.offline" : "errors.internal");
    return { key, technical: `${error.code} · HTTP ${error.status || "—"}` };
  }

  if (typeof error === "string") {
    const text = error.trim();
    if (!text) return null;
    const code = text.split(":")[0]?.trim() ?? "";
    const key = BY_CODE[code] ?? "errors.internal";
    return { key, technical: text };
  }

  return { key: "errors.internal", technical: String(error) };
}
