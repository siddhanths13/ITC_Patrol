"use client";

import { FormEvent, useEffect, useState } from "react";
import { api, ApiError } from "@/lib/api";

type SupplierEmail = { id: number; email: string; verified: boolean; source: string; created_at: string };
type Supplier = { id: number; gstin: string; name: string; phone: string | null; contact_person: string | null; created_at: string; emails: SupplierEmail[] };

export function SupplierDirectory() {
  const [rows, setRows] = useState<Supplier[]>([]);
  const [form, setForm] = useState({ gstin: "", name: "", email: "", phone: "", contact_person: "" });
  const [message, setMessage] = useState("");
  const [busy, setBusy] = useState(false);

  async function load() {
    setRows(await api<Supplier[]>("/api/suppliers"));
  }

  useEffect(() => {
    let active = true;
    async function initialLoad() {
      try {
        const suppliers = await api<Supplier[]>("/api/suppliers");
        if (active) setRows(suppliers);
      } catch (error) {
        if (active) setMessage(error instanceof ApiError ? error.message : "Could not load suppliers.");
      }
    }
    void initialLoad();
    return () => { active = false; };
  }, []);

  async function createSupplier(event: FormEvent) {
    event.preventDefault();
    setBusy(true);
    setMessage("");
    try {
      await api("/api/suppliers", { method: "POST", json: form });
      setForm({ gstin: "", name: "", email: "", phone: "", contact_person: "" });
      setMessage("Supplier saved. Confirm the email below before it can be used in a draft.");
      await load();
    } catch (error) {
      setMessage(error instanceof ApiError ? error.message : "Could not save supplier.");
    } finally { setBusy(false); }
  }

  async function importFile(file?: File) {
    if (!file) return;
    const data = new FormData();
    data.set("file", file);
    setBusy(true);
    try {
      const result = await api<{ imported: number; rejected: { row: number; message: string }[] }>("/api/suppliers/import", { method: "POST", body: data });
      setMessage(`Imported ${result.imported} supplier rows; ${result.rejected.length} rows need correction.`);
      await load();
    } catch (error) {
      setMessage(error instanceof ApiError ? error.message : "Supplier import failed.");
    } finally { setBusy(false); }
  }

  async function verify(supplierId: number, emailId: number) {
    try {
      await api(`/api/suppliers/${supplierId}/emails/${emailId}/verify`, { method: "POST" });
      await load();
    } catch (error) {
      setMessage(error instanceof ApiError ? error.message : "Could not confirm supplier email.");
    }
  }

  const input = "mt-1 w-full rounded-md border border-zinc-300 bg-white px-3 py-2 text-sm dark:border-zinc-700 dark:bg-zinc-900";

  return (
    <section className="space-y-6">
      <header className="flex flex-wrap items-end justify-between gap-3">
        <div><h1 className="text-xl font-semibold">Supplier directory</h1><p className="mt-1 text-sm text-zinc-600 dark:text-zinc-400">GSTIN identifies a supplier. Invoice-discovered and imported addresses stay unverified until you confirm them.</p></div>
        <label className="cursor-pointer rounded-md border border-zinc-300 px-3 py-2 text-sm dark:border-zinc-700">
          Import CSV / Excel<input className="sr-only" type="file" accept=".csv,.xlsx,.xls" disabled={busy} onChange={(event) => void importFile(event.target.files?.[0])} />
        </label>
      </header>
      {message && <p role="status" className="text-sm text-zinc-700 dark:text-zinc-300">{message}</p>}
      <form onSubmit={createSupplier} className="grid gap-3 border-y border-zinc-200 py-4 sm:grid-cols-2 lg:grid-cols-3 dark:border-zinc-800">
        <label className="text-sm">Supplier GSTIN<input required value={form.gstin} onChange={(event) => setForm({ ...form, gstin: event.target.value.toUpperCase() })} maxLength={15} className={`${input} font-mono`} /></label>
        <label className="text-sm">Supplier name<input required value={form.name} onChange={(event) => setForm({ ...form, name: event.target.value })} className={input} /></label>
        <label className="text-sm">Email address<input type="email" value={form.email} onChange={(event) => setForm({ ...form, email: event.target.value })} className={input} /></label>
        <label className="text-sm">Phone<input value={form.phone} onChange={(event) => setForm({ ...form, phone: event.target.value })} className={input} /></label>
        <label className="text-sm">Contact person<input value={form.contact_person} onChange={(event) => setForm({ ...form, contact_person: event.target.value })} className={input} /></label>
        <div className="flex items-end"><button disabled={busy} className="rounded-md bg-emerald-700 px-4 py-2 text-sm font-medium text-white disabled:opacity-50">Add supplier</button></div>
      </form>
      <div className="overflow-x-auto border-y border-zinc-200 dark:border-zinc-800">
        <table className="w-full min-w-[48rem] text-left text-sm">
          <thead className="border-b border-zinc-200 text-xs uppercase text-zinc-500 dark:border-zinc-800"><tr><th className="py-2 pr-4">Supplier</th><th className="py-2 pr-4">GSTIN</th><th className="py-2 pr-4">Contact</th><th className="py-2">Email addresses</th></tr></thead>
          <tbody className="divide-y divide-zinc-200 dark:divide-zinc-800">
            {rows.map((supplier) => <tr key={supplier.id} className="align-top"><td className="py-3 pr-4"><div className="font-medium">{supplier.name}</div><div className="text-xs text-zinc-500">Added {new Date(supplier.created_at).toLocaleDateString()}</div></td><td className="py-3 pr-4 font-mono">{supplier.gstin}</td><td className="py-3 pr-4">{supplier.contact_person || "—"}<div className="text-xs text-zinc-500">{supplier.phone || ""}</div></td><td className="py-3">{supplier.emails.length ? <ul className="space-y-2">{supplier.emails.map((email) => <li key={email.id} className="flex flex-wrap items-center gap-2"><a href={`mailto:${email.email}`} className="underline decoration-dotted">{email.email}</a><span className={`text-xs ${email.verified ? "text-emerald-700" : "text-amber-700"}`}>{email.verified ? "Verified by owner" : `Unverified · ${email.source}`}</span>{!email.verified && <button onClick={() => void verify(supplier.id, email.id)} className="rounded border border-zinc-300 px-2 py-1 text-xs dark:border-zinc-700">Confirm address</button>}</li>)}</ul> : <span className="text-zinc-500">No email saved</span>}</td></tr>)}
            {!rows.length && <tr><td colSpan={4} className="py-8 text-center text-zinc-500">No suppliers yet.</td></tr>}
          </tbody>
        </table>
      </div>
    </section>
  );
}
