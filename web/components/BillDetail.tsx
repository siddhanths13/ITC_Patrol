"use client";

import Link from "next/link";
import { useEffect, useRef, useState } from "react";
import { api, ApiError } from "@/lib/api";
import { money, ResultItem, STATUS_LABEL, STATUS_STYLE, TIER_TEXT } from "@/lib/results";

type Props = { item: ResultItem; onClose: () => void; onChanged: () => Promise<void> };

const FIELDS = [
  ["supplier_gstin", "Supplier GSTIN"],
  ["supplier_name", "Supplier name"],
  ["invoice_no", "Invoice number"],
  ["invoice_date", "Invoice date"],
  ["taxable", "Taxable value"],
  ["igst", "IGST"],
  ["cgst", "CGST"],
  ["sgst", "SGST"],
  ["total", "Invoice total"],
] as const;
type FieldKey = (typeof FIELDS)[number][0];

// Doubtful reads are pre-filled as suggestions, flagged so the owner checks them before saving.
function initial(item: ResultItem): Record<FieldKey, string> {
  const current: Record<FieldKey, string | null> = {
    supplier_gstin: item.supplier_gstin,
    supplier_name: item.supplier_name,
    invoice_no: item.invoice_no,
    invoice_date: item.invoice_date,
    taxable: item.taxable,
    igst: item.igst,
    cgst: item.cgst,
    sgst: item.sgst,
    total: item.bill_total,
  };
  const out = {} as Record<FieldKey, string>;
  for (const [k] of FIELDS) out[k] = current[k] ?? item.suggestions[k] ?? "";
  return out;
}

export function BillDetail({ item, onClose, onChanged }: Props) {
  const closeRef = useRef<HTMLButtonElement>(null);
  const [editing, setEditing] = useState(false);
  const [form, setForm] = useState(() => initial(item));
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    closeRef.current?.focus();
    const onKey = (e: KeyboardEvent) => e.key === "Escape" && onClose();
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [onClose]);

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
    for (const [k] of FIELDS) body[k] = form[k].trim() === "" ? null : form[k].trim();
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
        </p>
        <p className="mt-2 text-sm">{item.explanation}</p>
        {item.suggested_gstin && (
          <p className="mt-2 rounded-lg bg-sky-50 px-3 py-2 text-sm dark:bg-sky-950">
            GSTR-2B suggests the supplier GSTIN is <span className="font-mono">{item.suggested_gstin}</span>. Confirming the match accepts it.
          </p>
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
        {error && <p role="alert" className="mt-2 text-sm text-red-700 dark:text-red-400">{error}</p>}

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
                    onChange={(e) => setForm({ ...form, [key]: key === "supplier_gstin" ? e.target.value.toUpperCase() : e.target.value })}
                    type={key === "invoice_date" ? "date" : "text"}
                    inputMode={["taxable", "igst", "cgst", "sgst", "total"].includes(key) ? "decimal" : undefined}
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
