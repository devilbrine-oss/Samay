import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { StatusBadge } from "@/components/StatusBadge";
import { StatusSchema } from "@/lib/schemas";
import { dictionaries, type Lang, type TKey } from "@/lib/i18n";

const STATUSES = [...StatusSchema.options];
const LANGS: Lang[] = ["en", "ne"];
const FORBIDDEN = /fake|authentic/i;

describe("StatusBadge", () => {
  for (const lang of LANGS) {
    for (const status of STATUSES) {
      it(`renders ${status} in ${lang}`, () => {
        render(<StatusBadge status={status} lang={lang} />);
        const badge = screen.getByTestId("status-badge");
        expect(badge).toHaveTextContent(dictionaries[lang][`status.${status}` as TKey]);
        expect(document.body.textContent ?? "").not.toMatch(FORBIDDEN);
      });
    }
  }

  it("renders all five statuses together without forbidden wording", () => {
    render(
      <div>
        {STATUSES.map((s) => <StatusBadge key={s} status={s} />)}
      </div>,
    );
    expect(screen.getAllByTestId("status-badge")).toHaveLength(5);
    expect(document.body.textContent ?? "").not.toMatch(FORBIDDEN);
  });

  it("uses the exact required Nepali verdict strings", () => {
    render(<StatusBadge status="CONSISTENT_WITH_CLAIMED_INTERVAL" lang="ne" />);
    expect(screen.getByTestId("status-badge")).toHaveTextContent("दावी गरिएको समयसँग मेल खाने");
  });
});
