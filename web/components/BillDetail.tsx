"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useEffect, useRef, useState } from "react";
import { api, ApiError } from "@/lib/api";
import { money, readingStatusLabel, ResultItem, STATUS_LABEL, STATUS_STYLE, TIER_TEXT } from "@/lib/results";

type Props = { item: ResultItem; onClose: () => void; onChanged: () => Promise<void> };
type SupplierContact = { id: number; gstin: string; name: string; emails: { id: number; email: string; verified: boolean; source: string }[] };

const FIELDS = [
  ["supplier_gstin", "Supplier GSTIN"],
  ["buyer_gstin", "Buyer GSTIN"],
  ["supplier_name", "Supplier name"],
  ["invoice_no", "Invoice number"],
  ["invoice_date", "Invoice date"],
  ["taxable", "Taxable value"],
  ["igst", "IGST"],
  ["cgst", "CGST"],
  ["sgst", "SGST"],
  ["cess", "Cess"],
  ["total", "Invoice total"],
] as const;
type FieldKey = (typeof FIELDS)[number][0];

// Doubtful reads are pre-filled as suggestions, flagged so the owner checks them before saving.
function initial(item: ResultItem): Record<FieldKey, string> {
  const current: Record<FieldKey, string | null> = {
    supplier_gstin: item.supplier_gstin,
    buyer_gstin: item.buyer_gstin,
    supplier_name: item.supplier_name,
    invoice_no: item.invoice_no,
    invoice_date: item.invoice_date,
    taxable: item.taxable,
    igst: item.igst,
    cgst: item.cgst,
    sgst: item.sgst,
    cess: item.cess,
    total: item.bill_total,
  };
  const out = {} as Record<FieldKey, string>;
  for (const [k] of FIELDS) out[k] = current[k] ?? item.suggestions[k] ?? "";
  return out;
}

export function BillDetail({ item, onClose, onChanged }: Props) {
  const router = useRouter();
  const closeRef = useRef<HTMLButtonElement>(null);
  const [editing, setEditing] = useState(false);
  const [form, setForm] = useState(() => initial(item));
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [supplier, setSupplier] = useState<SupplierContact | null>(null);
  const [selectedEmail, setSelectedEmail] = useState<number | "">("");
  const [communicationNotice, setCommunicationNotice] = useState("");

  useEffect(() => {
    closeRef.current?.focus();
    const onKey = (e: KeyboardEvent) => e.key === "Escape" && onClose();
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [onClose]);

  useEffect(() => {
    if (!item.supplier_gstin) return;
    let active = true;
    api<SupplierContact>(`/api/suppliers/by-gstin/${item.supplier_gstin}`)
      .then((result) => { if (active) { setSupplier(result); setSelectedEmail(result.emails.find((email) => email.verified)?.id ?? ""); } })
      .catch(() => { if (active) setSupplier(null); });
    return () => { active = false; };
  }, [item.supplier_gstin]);

  async function prepareEmail() {
    setBusy(true);
    setCommunicationNotice("");
    try {
      if (!supplier && item.supplier_gstin) {
        const created = await api<SupplierContact>("/api/suppliers", { method: "POST", json: { gstin: item.supplier_gstin, name: item.supplier_name || item.supplier_gstin } });
        setSupplier(created);
        if (item.suggestions.supplier_email) {
          const updated = await api<SupplierContact>(`/api/suppliers/${created.id}`, { method: "PATCH", json: { email: item.suggestions.supplier_email } });
          setSupplier(updated);
        }
        setCommunicationNotice("Supplier saved. Confirm a contact email in the Supplier directory before preparing a sendable draft.");
        return;
      }
      const result = await api<{ id: number }>("/api/communications/generate", {
        method: "POST",
        json: { invoice_id: item.invoice_id, ...(selectedEmail ? { supplier_email_id: selectedEmail } : {}) },
      });
      router.push(`/communication?view=drafts&draft=${result.id}`);
    } catch (e) {
      setCommunicationNotice(e instanceof ApiError ? e.message : "Could not prepare supplier email.");
    } finally { setBusy(false); }
  }

  async function act(path: string) {
    setBusy(true);
    setError("");
    try {
      await api(path, { method: "POST" });
      await onChanged();
    } catch (e) {
      setError(e instanceof ApiError ? e.message : "Could not reach the server.");
    } finally {
      setBusy(false);
    }
  }

  async function save(e: React.FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError("");
    const body: Record<string, string | null> = {};
    const original = initial(item);
    for (const [k] of FIELDS) {
      if (form[k] !== original[k]) body[k] = form[k].trim() === "" ? null : form[k].trim();
    }
    try {
      await api(`/api/bills/${item.invoice_id}/fields`, { method: "PATCH", json: body });
      setEditing(false);
      await onChanged();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Could not reach the server.");
    } finally {
      setBusy(false);
    }
  }

  const input = "mt-1 w-full rounded-lg border border-zinc-300 bg-white px-3 py-2 text-base dark:border-zinc-700 dark:bg-zinc-900";

  return (
    <div className="fixed inset-0 z-20 flex justify-end bg-black/50" onClick={onClose}>
      <aside
        role="dialog"
        aria-modal="true"
        aria-label="Bill details"
        onClick={(e) => e.stopPropagation()}
        className="h-full w-full max-w-xl overflow-y-auto bg-white p-4 shadow-xl dark:bg-zinc-950"
      >
        <div className="flex items-start justify-between gap-3">
          <div>
            <h2 className="text-lg font-semibold">{item.invoice_no ?? "Invoice number unreadable"}</h2>
            <p className="text-sm text-zinc-600 dark:text-zinc-400">{item.supplier_name ?? "Supplier unknown"}</p>
          </div>
          <button ref={closeRef} onClick={onClose} className="rounded-lg border border-zinc-300 px-3 py-1.5 text-sm dark:border-zinc-700">
            Close
          </button>
        </div>

        <p className="mt-3 flex flex-wrap items-center gap-2 text-sm">
          <span className={`rounded-full px-2.5 py-1 text-xs font-medium ${STATUS_STYLE[item.status] ?? ""}`}>
            {STATUS_LABEL[item.status] ?? item.status}
          </span>
          <span className="text-zinc-600 dark:text-zinc-400">{TIER_TEXT[item.tier] ?? item.tier}</span>
          <span className="rounded-full bg-zinc-100 px-2.5 py-1 text-xs font-medium dark:bg-zinc-800">{readingStatusLabel(item)}</span>
        </p>
        <p className="mt-2 text-sm">{item.explanation}</p>
        {item.suggested_gstin && (
          <p className="mt-2 rounded-lg bg-sky-50 px-3 py-2 text-sm dark:bg-sky-950">
            GSTR-2B suggests the supplier GSTIN is <span className="font-mono">{item.suggested_gstin}</span>. Confirming the match accepts it.
          </p>
        )}
        {item.resolution && (
          <section className="mt-3 rounded-lg border border-emerald-300 bg-emerald-50 p-3 text-sm text-emerald-950 dark:border-emerald-800 dark:bg-emerald-950 dark:text-emerald-100">
            <h3 className="font-semibold">Cross-period resolution</h3>
            <p className="mt-1">
              {item.resolution.source_month} {item.resolution.source_status} was resolved by the {item.resolution.resolution_month} GSTR-2B record on {new Date(item.resolution.resolved_at).toLocaleString()}.
            </p>
            <dl className="mt-2 grid grid-cols-2 gap-x-3 gap-y-1">
              <dt>Original GSTR-2B amount</dt><dd>{money(item.resolution.original_amount)}</dd>
              <dt>Invoice amount</dt><dd>{money(item.resolution.invoice_amount)}</dd>
              <dt>Corrected reported amount</dt><dd>{money(item.resolution.corrected_amount)}</dd>
            </dl>
          </section>
        )}

        {item.awaiting_confirmation && item.match_id != null && (
          <div className="mt-3 flex gap-2">
            <button disabled={busy} onClick={() => act(`/api/matches/${item.match_id}/confirm`)} className="rounded-lg bg-emerald-700 px-4 py-2 font-medium text-white disabled:opacity-60">
              Confirm match
            </button>
            <button disabled={busy} onClick={() => act(`/api/matches/${item.match_id}/reject`)} className="rounded-lg border border-zinc-300 px-4 py-2 font-medium dark:border-zinc-700">
              Reject
            </button>
          </div>
        )}
        {item.read_notes.length > 0 && (
          <ul className="mt-3 list-disc space-y-1 rounded-lg bg-amber-50 py-2 pl-7 pr-3 text-sm text-amber-950 dark:bg-amber-950 dark:text-amber-100">
            {item.read_notes.map((n, i) => <li key={i}>{n}</li>)}
          </ul>
        )}
        {item.supplier_gstin && ["mismatch", "missing", "pending"].includes(item.status) && !item.resolution && (
          <section className="mt-3 border-y border-zinc-200 py-3 text-sm dark:border-zinc-800">
            <p className="font-medium">SUPPLIER: {item.supplier_name ?? "Unknown supplier"}</p>
            <p className="font-mono text-xs">GSTIN: {item.supplier_gstin}</p>
            {supplier?.emails.length ? (
              <label className="mt-2 block max-w-sm text-xs text-zinc-600 dark:text-zinc-400">
                Supplier email
                <select value={selectedEmail} onChange={(event) => setSelectedEmail(Number(event.target.value))} className="mt-1 w-full rounded-md border border-zinc-300 bg-white px-2 py-2 text-sm dark:border-zinc-700 dark:bg-zinc-900">
                  <option value="">Choose verified address</option>
                  {supplier.emails.map((email) => <option key={email.id} value={email.id} disabled={!email.verified}>{email.email}{email.verified ? " · verified" : " · unverified"}</option>)}
                </select>
              </label>
            ) : item.suggestions.supplier_email ? (
              <p className="mt-1 text-xs text-amber-700">Invoice shows {item.suggestions.supplier_email}; save and confirm it in the Supplier directory.</p>
            ) : <p className="mt-1 text-xs text-zinc-500">No supplier email saved. Add one in the Supplier directory.</p>}
            {communicationNotice && <p role="status" className="mt-2 text-xs text-amber-700">{communicationNotice}</p>}
            <button disabled={busy || (supplier !== null && !selectedEmail)} onClick={() => void prepareEmail()} className="mt-2 rounded-md bg-emerald-700 px-3 py-2 text-xs font-medium text-white disabled:opacity-50">VIEW EMAIL</button>
          </section>
        )}
        {error && <p role="alert" className="mt-2 text-sm text-red-700 dark:text-red-400">{error}</p>}
        {item.retry_eligible && (
          <button
            disabled={busy}
            onClick={async () => {
              setBusy(true);
              setError("");
              try {
                const result = await api<{ success: boolean; message: string }>(`/api/invoices/${item.invoice_id}/retry-reading`, { method: "POST" });
                if (!result.success) setError(result.message);
                await onChanged();
              } catch (e) {
                setError(e instanceof ApiError ? e.message : "Could not reach the server.");
              } finally {
                setBusy(false);
              }
            }}
            className="mt-3 rounded-lg bg-emerald-700 px-4 py-2 text-sm font-medium text-white disabled:opacity-60"
          >
            {busy ? "PROCESSING" : "RETRY AI READING"}
          </button>
        )}

        <div className="mt-4 grid gap-4 sm:grid-cols-2">
          <div>
            <h3 className="mb-1 text-sm font-medium">Bill</h3>
            {item.content_type.startsWith("image/") ? (
              // eslint-disable-next-line @next/next/no-img-element
              <img src={`/api/bills/${item.invoice_id}/file`} alt={`Bill ${item.original_name}`} className="max-h-80 w-full rounded-lg border border-zinc-200 object-contain dark:border-zinc-800" />
            ) : (
              <a href={`/api/bills/${item.invoice_id}/file`} target="_blank" rel="noreferrer" className="text-sm text-emerald-700 underline dark:text-emerald-400">
                Open the PDF
              </a>
            )}
          </div>
          <div>
            <h3 className="mb-1 text-sm font-medium">Bill vs GSTR-2B</h3>
            {item.compared.length === 0 ? (
              <p className="text-sm text-zinc-500">No GSTR-2B row to compare with.</p>
            ) : (
              <table className="w-full text-sm">
                <thead>
                  <tr className="text-left text-xs text-zinc-500">
                    <th className="py-1 pr-2 font-normal">Field</th>
                    <th className="py-1 pr-2 font-normal">Bill</th>
                    <th className="py-1 font-normal">GSTR-2B</th>
                  </tr>
                </thead>
                <tbody>
                  {item.compared.map((c) => (
                    <tr key={c.field} className={c.same ? "" : "bg-red-50 font-medium text-red-900 dark:bg-red-950 dark:text-red-200"}>
                      <td className="py-1 pr-2">{c.same ? c.field : `${c.field} (differs)`}</td>
                      <td className="py-1 pr-2">{c.field === "invoice date" ? c.bill : money(c.bill)}</td>
                      <td className="py-1">{c.field === "invoice date" ? c.gstr2b : money(c.gstr2b)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            )}
          </div>
        </div>

        <div className="mt-6 border-t border-zinc-200 pt-4 dark:border-zinc-800">
          {!editing ? (
            <button onClick={() => { setForm(initial(item)); setEditing(true); }} className="rounded-lg border border-zinc-300 px-4 py-2 text-sm dark:border-zinc-700">
              {item.doubtful.length > 0 || item.read_status === "unread" ? "Check and enter the bill fields" : "Correct the bill fields"}
            </button>
          ) : (
            <form onSubmit={save} className="space-y-3">
              <p className="text-sm text-zinc-600 dark:text-zinc-400">Leave a field empty if it cannot be read. Saving re-runs matching for this month.</p>
              {FIELDS.map(([key, label]) => (
                <label key={key} className="block text-sm font-medium">
                  {label}
                  {item.doubtful.includes(key) && <span className="ml-2 text-xs font-normal text-amber-700 dark:text-amber-400">Doubtful read: please check</span>}
                  <input
                    value={form[key]}
                    onChange={(e) => setForm({ ...form, [key]: ["supplier_gstin", "buyer_gstin"].includes(key) ? e.target.value.toUpperCase() : e.target.value })}
                    type={key === "invoice_date" ? "date" : "text"}
                    inputMode={["taxable", "igst", "cgst", "sgst", "cess", "total"].includes(key) ? "decimal" : undefined}
                    className={input}
                  />
                </label>
              ))}
              <div className="flex gap-2">
                <button disabled={busy} className="rounded-lg bg-emerald-700 px-4 py-2 font-medium text-white disabled:opacity-60">Save</button>
                <button type="button" onClick={() => setEditing(false)} className="rounded-lg border border-zinc-300 px-4 py-2 dark:border-zinc-700">Cancel</button>
              </div>
            </form>
          )}
          <p className="mt-4 text-xs text-zinc-500">
            <Link href="/upload" className="underline">Upload more bills</Link> to re-run matching.
          </p>
        </div>
      </aside>
    </div>
  );
}
