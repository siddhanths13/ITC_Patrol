"use client";

import { useState } from "react";
import { useMe } from "@/components/RequireAuth";
import { api, ApiError, Me, setCsrf } from "@/lib/api";

export function SettingsForm() {
  const { me, setMe } = useMe();
  const [gstin, setGstin] = useState(me.gstin);
  const [msg, setMsg] = useState<{ ok: boolean; text: string } | null>(null);
  const [busy, setBusy] = useState(false);

  async function save(e: React.FormEvent) {
    e.preventDefault();
    if (gstin === me.gstin) return;
    if (!window.confirm("Changing the GSTIN will recalculate all results for your uploaded months. Continue?")) return;
    setBusy(true);
    setMsg(null);
    try {
      const updated = await api<Me>("/api/auth/gstin", { method: "PATCH", json: { gstin: gstin.trim().toUpperCase() } });
      setCsrf(updated.csrf_token);
      setMe(updated);
      setGstin(updated.gstin);
      setMsg({ ok: true, text: "GSTIN updated." });
    } catch (err) {
      setMsg({ ok: false, text: err instanceof ApiError ? err.message : "Could not reach the server." });
    } finally {
      setBusy(false);
    }
  }

  return (
    <section>
      <h1 className="text-xl font-semibold">Settings</h1>
      <form onSubmit={save} className="mt-4 max-w-sm space-y-3">
        <label className="block text-sm font-medium">
          Shop GSTIN
          <input
            value={gstin}
            onChange={(e) => setGstin(e.target.value.toUpperCase())}
            maxLength={15}
            spellCheck={false}
            className="mt-1 w-full rounded-lg border border-zinc-300 bg-white px-3 py-2.5 font-mono text-base dark:border-zinc-700 dark:bg-zinc-900"
          />
        </label>
        <p className="text-xs text-zinc-500">Changing it recalculates results for your uploaded months.</p>
        {msg && (
          <p role="status" className={`text-sm ${msg.ok ? "text-emerald-700" : "text-red-700"}`}>
            {msg.text}
          </p>
        )}
        <button
          disabled={busy || gstin === me.gstin}
          className="rounded-lg bg-emerald-700 px-4 py-2.5 font-medium text-white disabled:opacity-50"
        >
          Save
        </button>
      </form>
    </section>
  );
}
