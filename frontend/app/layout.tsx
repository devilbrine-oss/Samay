import type { Metadata } from "next";
import type { ReactNode } from "react";
import "./globals.css";
import { AppShell } from "@/components/AppShell";
import { notoSansDevanagari, plexMono, plexSans } from "./fonts";

export const metadata: Metadata = {
  title: "SAMAY — ENF Forensic Console",
  description: "Offline ENF audio-forensics dashboard (experimental).",
};

export default function RootLayout({ children }: { children: ReactNode }): JSX.Element {
  return (
    <html
      lang="en"
      className={`${plexSans.variable} ${plexMono.variable} ${notoSansDevanagari.variable}`}
    >
      <body>
        <AppShell>{children}</AppShell>
      </body>
    </html>
  );
}
