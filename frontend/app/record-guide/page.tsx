"use client";
// Recording guide: what the extractor actually needs from a recording, written
// for the person holding the phone, not for an engineer.
import Link from "next/link";
import { Card } from "@/components/Card";
import { useT, type TKey } from "@/lib/i18n";

const SECTIONS: Array<{ title: TKey; points: TKey[] }> = [
  {
    title: "guide.record.where.title",
    points: [
      "guide.record.where.1",
      "guide.record.where.2",
      "guide.record.where.3",
    ],
  },
  {
    title: "guide.record.settings.title",
    points: [
      "guide.record.settings.1",
      "guide.record.settings.2",
      "guide.record.settings.3",
      "guide.record.settings.4",
    ],
  },
  {
    title: "guide.record.take.title",
    points: [
      "guide.record.take.1",
      "guide.record.take.2",
      "guide.record.take.3",
      "guide.record.take.4",
    ],
  },
  {
    title: "guide.record.time.title",
    points: ["guide.record.time.1", "guide.record.time.2", "guide.record.time.3"],
  },
];

const GATES: Array<{ label: TKey; value: TKey }> = [
  { label: "guide.record.gates.band.label", value: "guide.record.gates.band.value" },
  { label: "guide.record.gates.snr.label", value: "guide.record.gates.snr.value" },
  { label: "guide.record.gates.length.label", value: "guide.record.gates.length.value" },
  { label: "guide.record.gates.harmonics.label", value: "guide.record.gates.harmonics.value" },
  { label: "guide.record.gates.clipping.label", value: "guide.record.gates.clipping.value" },
  { label: "guide.record.gates.file.label", value: "guide.record.gates.file.value" },
];

export default function RecordGuidePage(): JSX.Element {
  const { t } = useT();

  return (
    <div className="mx-auto max-w-3xl space-y-4">
      <header className="space-y-1">
        <h1 className="text-xl font-semibold text-text">{t("guide.record.title")}</h1>
        <p className="text-sm leading-relaxed text-muted">{t("guide.record.intro")}</p>
      </header>

      {SECTIONS.map((section) => (
        <Card key={section.title} title={t(section.title)}>
          <ul className="list-disc space-y-1 pl-5 text-sm leading-relaxed text-text">
            {section.points.map((point) => (
              <li key={point}>{t(point)}</li>
            ))}
          </ul>
        </Card>
      ))}

      <Card title={t("guide.record.gates.title")}>
        <dl className="divide-y divide-border">
          {GATES.map((gate) => (
            <div key={gate.label} className="flex flex-wrap items-baseline justify-between gap-2 py-2">
              <dt className="text-sm text-muted">{t(gate.label)}</dt>
              <dd className="font-mono text-sm text-text">{t(gate.value)}</dd>
            </div>
          ))}
        </dl>
        <p className="mt-2 text-xs leading-relaxed text-muted">{t("guide.record.gates.note")}</p>
      </Card>

      <Card title={t("guide.record.check.title")} accent="ok">
        <p className="text-sm leading-relaxed text-text">{t("guide.record.check.body")}</p>
      </Card>

      <p className="text-[13px] leading-relaxed text-muted">{t("guide.record.note")}</p>

      <Link
        href="/examine"
        className="inline-flex min-h-[40px] items-center rounded border border-accent px-4 text-sm font-semibold text-accent hover:bg-accent-soft focus-ring"
      >
        {t("empty.goExamine")}
      </Link>
    </div>
  );
}
