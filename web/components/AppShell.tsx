"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { RequireAuth, useMe } from "@/components/RequireAuth";
import { api, setCsrf } from "@/lib/api";

function Shell({ children }: { children: React.ReactNode }) {
  const router = useRouter();
  const { me } = useMe();

  async function logout() {
    await api("/api/auth/logout", { method: "POST" }).catch(() => {});
    setCsrf("");
    router.replace("/login");
  }

  return (
    <div className="flex flex-1 flex-col">
      <header className="flex flex-wrap items-center justify-between gap-2 border-b border-zinc-200 px-4 py-3 dark:border-zinc-800">
        <nav className="flex flex-wrap items-center gap-x-4 gap-y-1 text-sm">
          <span className="whitespace-nowrap font-semibold">GST Credit Guardian</span>
          <Link href="/upload">Upload</Link>
          <Link href="/dashboard">Dashboard</Link>
          <Link href="/suppliers">Supplier directory</Link>
          <Link href="/communication">Supplier communication</Link>
          <Link href="/settings">Settings</Link>
        </nav>
        <div className="flex items-center gap-3 text-sm">
          <span className="hidden text-zinc-600 sm:inline dark:text-zinc-400">{me.email}</span>
          <button onClick={logout} className="rounded-lg border border-zinc-300 px-3 py-1.5 dark:border-zinc-700">
            Log out
          </button>
        </div>
      </header>
      <div className="mx-auto w-full max-w-5xl flex-1 px-4 py-6">{children}</div>
    </div>
  );
}

export function AppShell({ children }: { children: React.ReactNode }) {
  return (
    <RequireAuth>
      <Shell>{children}</Shell>
    </RequireAuth>
  );
}
