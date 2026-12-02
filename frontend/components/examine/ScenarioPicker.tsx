"use client";
import { useEffect, useState } from "react";
import { listScenarios, ApiError } from "@/lib/api";
import type { DemoScenario } from "@/lib/schemas";
import { useT } from "@/lib/i18n";
import { Card } from "@/components/Card";
import { DataKindBadge } from "@/components/DataKindBadge";
import { Skeleton } from "@/components/Skeleton";

export function ScenarioPicker({ onSelect, defaultOpen = false, collapsed = false }: {
  onSelect: (s: DemoScenario) => void;
  defaultOpen?: boolean;
  collapsed?: boolean;
}): JSX.Element {
  const { t } = useT();
  const [open, setOpen] = useState(defaultOpen);
  const [scenarios, setScenarios] = useState<DemoScenario[] | null>(null);
  const [error, setError] = useState<string | null>(null);

  // A link such as /examine?scenarios=1 asks for the list to be open.
  useEffect(() => {
    if (defaultOpen) setOpen(true);
  }, [defaultOpen]);

  // Once the examiner has their own recording, the teaching samples step back.
  useEffect(() => {
    if (collapsed) setOpen(false);
  }, [collapsed]);

  useEffect(() => {
    const ctrl = new AbortController();
    listScenarios(ctrl.signal)
      .then(setScenarios)
      .catch((e: unknown) => {
        if (!ctrl.signal.aborted) setError(e instanceof ApiError ? e.code : "error");
      });
    return () => ctrl.abort();
  }, []);

  return (
    <Card
      title={t("examine.trySample")}
      right={
        <button
          type="button"
          onClick={() => setOpen((o) => !o)}
          aria-expanded={open}
          className="min-h-[40px] rounded border border-input px-3 text-sm font-medium text-muted hover:text-text focus-ring"
        >
          {open ? t("common.hide") : t("common.show")}
        </button>
      }
    >
      {open && (
        <>
          {error && <div role="alert" className="text-sm text-bad">{error}</div>}
          {!scenarios && !error && <div className="space-y-2"><Skeleton /><Skeleton /><Skeleton /></div>}
          <ul className="space-y-2">
            {scenarios?.map((s) => (
              <li key={s.scenario_id}>
                <button
                  type="button"
                  onClick={() => onSelect(s)}
                  className="w-full rounded border border-border bg-panel-2 p-3 text-left hover:border-accent focus-ring"
                >
                  <div className="flex items-center justify-between gap-2">
                    <span className="text-sm font-semibold text-text">{s.title}</span>
                    <DataKindBadge kind={s.data_kind} />
                  </div>
                  {s.expected_status_hint && (
                    <div className="mt-1 font-mono text-xs text-muted">{s.expected_status_hint}</div>
                  )}
                </button>
              </li>
            ))}
          </ul>
        </>
      )}
    </Card>
  );
}
