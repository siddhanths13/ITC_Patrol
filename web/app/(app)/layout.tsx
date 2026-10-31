import { AppShell } from "@/components/AppShell";

// Auth is resolved in the browser (session cookie), so these pages have no meaningful static shell.
export const instant = false;

export default function AppLayout({ children }: { children: React.ReactNode }) {
  return <AppShell>{children}</AppShell>;
}
