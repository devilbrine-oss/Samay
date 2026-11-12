"use client";
import { useState, type ReactNode } from "react";
import { Sidebar } from "@/components/Sidebar";
import { TopBar } from "@/components/TopBar";
import { useAnalysis } from "@/lib/useAnalysis";

export function AppShell({ children }: { children: ReactNode }): JSX.Element {
  const [open, setOpen] = useState(false);
  const { analysisId, setAnalysisId } = useAnalysis();
  return (
    <div className="flex min-h-screen flex-col bg-bg text-text">
      <TopBar
        onToggleSidebar={() => setOpen((o) => !o)}
        analysisId={analysisId}
        onSelectAnalysis={setAnalysisId}
      />
      <div className="flex flex-1">
        <Sidebar open={open} onNavigate={() => setOpen(false)} />
        <main className="flex-1 overflow-x-hidden p-4 lg:p-6">{children}</main>
      </div>
    </div>
  );
}
