import type { Metadata } from "next";

import "./globals.css";

export const metadata: Metadata = {
  title: "AgentForge",
  description:
    "Visual platform to build, test, version, deploy and monitor AI agents. Phase 0 foundation.",
};

export default function RootLayout({ children }: Readonly<{ children: React.ReactNode }>) {
  return (
    <html lang="en" className="dark">
      <body className="min-h-screen antialiased">{children}</body>
    </html>
  );
}
