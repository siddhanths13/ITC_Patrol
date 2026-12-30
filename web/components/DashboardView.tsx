"use client";

import Link from "next/link";
import { createColumnHelper, createSortedRowModel, rowSortingFeature, SortingState, sortFn_alphanumeric, sortFn_basic, tableFeatures, useTable } from "@tanstack/react-table";
import { useCallback, useEffect, useMemo, useState } from "react";
import { BillDetail } from "@/components/BillDetail";
import { api, ApiError } from "@/lib/api";
import { money, previousMonth, readingStatusLabel, ResultItem, Results, STATUS_LABEL, STATUS_ORDER, STATUS_STYLE } from "@/lib/results";

type View = { month: string; data?: Results; error?: { status: number; message: string } };

const num = (v: string | null) => (v == null ? -1 : Number(v));

// Stable, module-scope table definition (required by TanStack Table v9).
const features = tableFeatures({
  rowSortingFeature,
  sortedRowModel: createSortedRowModel(),
  sortFns: { alphanumeric: sortFn_alphanumeric, basic: sortFn_basic },
});
const helper = createColumnHelper<typeof features, ResultItem>();
const columns = helper.columns([
  helper.display({ id: "thumb", header: "Bill", enableSorting: false }),
  helper.accessor((i) => i.supplier_name ?? "", { id: "supplier", header: "Supplier", sortFn: "alphanumeric" }),
  helper.accessor((i) => i.invoice_no ?? "", { id: "invoice", header: "Invoice no.", sortFn: "alphanumeric" }),
  helper.accessor((i) => num(i.bill_total), { id: "bill", header: "Bill amount", sortFn: "basic" }),
  helper.accessor((i) => num(i.gstr2b_total), { id: "twob", header: "2B amount", sortFn: "basic" }),
  helper.accessor((i) => STATUS_LABEL[i.status] ?? i.status, { id: "status", header: "Status", sortFn: "alphanumeric" }),
  helper.accessor((i) => i.tier, { id: "tier", header: "Tier", sortFn: "alphanumeric" }),
]);

function Cell({ item, column, onOpen }: { item: ResultItem; column: string; onOpen: (id: number) => void }) {
  switch (column) {
    case "thumb":
      return item.content_type.startsWith("image/") ? (
        // eslint-disable-next-line @next/next/no-img-element
        <img src={`/api/bills/${item.invoice_id}/file`} alt="" className="h-10 w-10 rounded object-cover" />
      ) : (
        <span className="flex h-10 w-10 items-center justify-center rounded bg-zinc-100 text-[10px] font-medium dark:bg-zinc-800">PDF</span>
      );
    case "supplier":
      return (
        <div className="space-y-1">
          <div>{item.supplier_name ?? <span className="text-zinc-500">Unknown</span>}</div>
          <div className="text-[11px] text-zinc-500">{readingStatusLabel(item)}</div>
          {item.doubtful.length > 0 && <div className="text-[11px] text-amber-700 dark:text-amber-400">Check uncertain fields</div>}
        </div>
      );
    case "invoice":
      return (
        <button onClick={() => onOpen(item.invoice_id)} className="text-left font-medium text-emerald-800 underline decoration-dotted underline-offset-2 dark:text-emerald-300">
          <span className="block">{item.invoice_no ?? "Unreadable"}</span>
          <span className="block max-w-48 truncate text-xs font-normal text-zinc-500">{item.original_name}</span>
        </button>
      );
    case "bill":
      return <>{money(item.bill_total)}</>;
    case "twob":
      return <>{money(item.gstr2b_total)}</>;
    case "status":
      return <span className={`whitespace-nowrap rounded-full px-2.5 py-1 text-xs font-medium ${STATUS_STYLE[item.status] ?? ""}`}>{STATUS_LABEL[item.status] ?? item.status}</span>;
    default:
      return <>{item.tier}</>;
  }
}

export function DashboardView() {
  const [month, setMonth] = useState(previousMonth);
  const [view, setView] = useState<View | null>(null);
  const [supplier, setSupplier] = useState("");
  const [status, setStatus] = useState("");
  const [sorting, setSorting] = useState<SortingState>([]);
  const [openId, setOpenId] = useState<number | null>(null);
  const [rowBusy, setRowBusy] = useState<number | null>(null);
  const [retryError, setRetryError] = useState("");
  const [bulkProgress, setBulkProgress] = useState<{ total: number; processed: number; succeeded: number; failed: number; errors: string[] } | null>(null);

  const fetchResults = useCallback((m: string) => api<Results>(`/api/months/${m}/results`), []);

  const refresh = useCallback(async () => {
    try {
      setView({ month, data: await fetchResults(month) });
    } catch (e) {
      setView({ month, error: { status: e instanceof ApiError ? e.status : 0, message: e instanceof ApiError ? e.message : "Could not reach the server." } });
    }
  }, [month, fetchResults]);

  useEffect(() => {
    if (!/^\d{4}-\d{2}$/.test(month)) return;
    let stale = false;
    fetchResults(month)
      .then((data) => !stale && setView({ month, data }))
      .catch((e) => !stale && setView({ month, error: { status: e instanceof ApiError ? e.status : 0, message: e instanceof ApiError ? e.message : "Could not reach the server." } }));
    return () => {
      stale = true;
    };
  }, [month, fetchResults]);

  const loading = view?.month !== month;
  const data = !loading ? view?.data : undefined;
  const error = !loading ? view?.error : undefined;

  const suppliers = useMemo(() => [...new Set((data?.items ?? []).map((i) => i.supplier_name).filter((s): s is string => !!s))].sort(), [data]);
  const rows = useMemo(
    () => (data?.items ?? []).filter((i) => (!supplier || i.supplier_name === supplier) && (!status || i.status === status)),
    [data, supplier, status],
  );

  const table = useTable({ features, columns, data: rows, state: { sorting }, onSortingChange: setSorting });

  const open = data?.items.find((i) => i.invoice_id === openId) ?? null;
  const select = "rounded-lg border border-zinc-300 bg-white px-3 py-2 text-sm dark:border-zinc-700 dark:bg-zinc-900";

  async function retryAll() {
    const candidates = (data?.items ?? []).filter((item) => item.retry_eligible);
    if (!candidates.length) return;
    setRetryError("");
    setBulkProgress({ total: candidates.length, processed: 0, succeeded: 0, failed: 0, errors: [] });
    for (const item of candidates) {
      let success = false;
      let message = "";
      try {
        const result = await api<{ success: boolean; message: string }>(`/api/invoices/${item.invoice_id}/retry-reading`, { method: "POST" });
        success = result.success;
        message = result.message;
      } catch (e) {
        message = e instanceof ApiError ? e.message : "Could not reach the server.";
      }
      setBulkProgress((current) => current && ({
        ...current,
        processed: current.processed + 1,
        succeeded: current.succeeded + (success ? 1 : 0),
        failed: current.failed + (success ? 0 : 1),
        errors: success ? current.errors : [...current.errors, `${item.original_name}: ${message}`],
      }));
      await refresh();
    }
  }

  return (
    <section className="space-y-6">
      <div className="flex flex-wrap items-end justify-between gap-3">
        <h1 className="text-xl font-semibold">Dashboard</h1>
        <label className="text-sm font-medium">
          Month
          <input type="month" value={month} onChange={(e) => { setMonth(e.target.value); setOpenId(null); }} className="ml-2 rounded-lg border border-zinc-300 bg-white px-3 py-2 dark:border-zinc-700 dark:bg-zinc-900" />
        </label>
      </div>

      {loading && <p className="text-sm text-zinc-500">Loading…</p>}

      {error && error.status === 409 && (
        <div role="status" className="rounded-xl border border-amber-300 bg-amber-50 p-4 text-sm text-amber-900 dark:border-amber-800 dark:bg-amber-950 dark:text-amber-100">
          <p className="font-medium">The dashboard is locked for this month.</p>
          <p className="mt-1">{error.message}</p>
          <Link href="/upload" className="mt-2 inline-block font-medium underline">Go to Upload</Link>
        </div>
      )}
      {error && error.status !== 409 && <p role="alert" className="text-sm text-red-700">{error.message}</p>}

      {data && (
        <>
          <div className="flex flex-wrap items-center gap-3">
            <button
              disabled={!!bulkProgress && bulkProgress.processed < bulkProgress.total || !data.items.some((item) => item.retry_eligible)}
              onClick={retryAll}
              className="rounded-lg bg-emerald-700 px-4 py-2 text-sm font-semibold text-white disabled:opacity-50"
            >
              {bulkProgress && bulkProgress.processed < bulkProgress.total ? "PROCESSING READINGS" : "RETRY ALL FAILED READINGS"}
            </button>
            {bulkProgress && (
              <p role="status" className="text-sm text-zinc-600 dark:text-zinc-400">
                Processed {bulkProgress.processed} of {bulkProgress.total} · {bulkProgress.succeeded} succeeded · {bulkProgress.failed} failed
              </p>
            )}
          </div>
          {bulkProgress?.errors.length ? (
            <ul className="space-y-1 text-sm text-red-700 dark:text-red-400" role="status">
              {bulkProgress.errors.map((message, index) => <li key={`${index}-${message}`}>{message}</li>)}
            </ul>
          ) : null}
          {retryError && <p role="alert" className="text-sm text-red-700">{retryError}</p>}
          <div className="rounded-2xl bg-emerald-700 p-5 text-white">
            <p className="text-sm opacity-90">Claimable ITC this month</p>
            <p className="mt-1 text-4xl font-semibold tracking-tight">{money(data.claimable_itc)}</p>
            <p className="mt-1 text-xs opacity-90">Matched bills, plus likely matches you have confirmed. Only where ITC is available.</p>
          </div>

          <div className="grid grid-cols-2 gap-3 sm:grid-cols-3 lg:grid-cols-4">
            {STATUS_ORDER.map((s) => (
              <button
                key={s}
                onClick={() => setStatus(status === s ? "" : s)}
                aria-pressed={status === s}
                className={`rounded-xl border p-3 text-left ${status === s ? "border-emerald-600 ring-2 ring-emerald-600/30" : "border-zinc-200 dark:border-zinc-800"}`}
              >
                <span className={`rounded-full px-2 py-0.5 text-xs font-medium ${STATUS_STYLE[s]}`}>{STATUS_LABEL[s]}</span>
                <p className="mt-2 text-2xl font-semibold">{data.summary[s]?.count ?? 0}</p>
                <p className="text-xs text-zinc-600 dark:text-zinc-400">{money(data.summary[s]?.total ?? "0")}</p>
              </button>
            ))}
            <div className="rounded-xl border border-zinc-200 p-3 dark:border-zinc-800">
              <span className="rounded-full bg-zinc-100 px-2 py-0.5 text-xs font-medium dark:bg-zinc-800">In 2B, no bill</span>
              <p className="mt-2 text-2xl font-semibold">{data.in_2b_no_bill.length}</p>
              <p className="text-xs text-zinc-600 dark:text-zinc-400">Listed below</p>
            </div>
          </div>

          <div>
            <div className="mb-3 flex flex-wrap gap-2">
              <label className="sr-only" htmlFor="f-supplier">Filter by supplier</label>
              <select id="f-supplier" value={supplier} onChange={(e) => setSupplier(e.target.value)} className={select}>
                <option value="">All suppliers</option>
                {suppliers.map((s) => <option key={s}>{s}</option>)}
              </select>
              <label className="sr-only" htmlFor="f-status">Filter by status</label>
              <select id="f-status" value={status} onChange={(e) => setStatus(e.target.value)} className={select}>
                <option value="">All statuses</option>
                {STATUS_ORDER.map((s) => <option key={s} value={s}>{STATUS_LABEL[s]}</option>)}
              </select>
              {(supplier || status) && <button onClick={() => { setSupplier(""); setStatus(""); }} className="text-sm underline">Clear filters</button>}
            </div>

            {rows.length === 0 ? (
              <p className="text-sm text-zinc-500">{data.items.length === 0 ? "No bills for this month." : "No bills match these filters."}</p>
            ) : (
              <div className="overflow-x-auto rounded-xl border border-zinc-200 dark:border-zinc-800">
                <table className="w-full min-w-[40rem] text-sm">
                  <thead className="bg-zinc-50 text-left text-xs text-zinc-600 dark:bg-zinc-900 dark:text-zinc-400">
                    {table.getHeaderGroups().map((hg) => (
                      <tr key={hg.id}>
                        {hg.headers.map((h) => {
                          const dir = h.column.getIsSorted();
                          return (
                            <th key={h.id} className="px-3 py-2 font-medium" aria-sort={dir === "asc" ? "ascending" : dir === "desc" ? "descending" : undefined}>
                              {h.column.getCanSort() ? (
                                <button onClick={h.column.getToggleSortingHandler()} className="inline-flex items-center gap-1">
                                  <table.FlexRender header={h} />
                                  <span aria-hidden>{dir === "asc" ? "▲" : dir === "desc" ? "▼" : ""}</span>
                                </button>
                              ) : (
                                <table.FlexRender header={h} />
                              )}
                            </th>
                          );
                        })}
                        <th className="px-3 py-2 font-medium"><span className="sr-only">Actions</span></th>
                      </tr>
                    ))}
                  </thead>
                  <tbody className="divide-y divide-zinc-200 dark:divide-zinc-800">
                    {table.getRowModel().rows.map((r) => (
                      <tr key={r.id} className="align-middle">
                        {r.getAllCells().map((c) => <td key={c.id} className="px-3 py-2"><Cell item={r.original} column={c.column.id} onOpen={setOpenId} /></td>)}
                        <td className="px-3 py-2 text-right">
                          <span className="inline-flex flex-wrap justify-end gap-1">
                            {r.original.retry_eligible && (
                              <button
                                disabled={rowBusy === r.original.invoice_id || (!!bulkProgress && bulkProgress.processed < bulkProgress.total)}
                                onClick={async () => {
                                  setRowBusy(r.original.invoice_id);
                                  setRetryError("");
                                  try {
                                    const result = await api<{ success: boolean; message: string }>(`/api/invoices/${r.original.invoice_id}/retry-reading`, { method: "POST" });
                                    if (!result.success) setRetryError(`${r.original.original_name}: ${result.message}`);
                                    await refresh();
                                  } catch (e) {
                                    setRetryError(e instanceof ApiError ? e.message : "Could not reach the server.");
                                  } finally {
                                    setRowBusy(null);
                                  }
                                }}
                                className="rounded-lg border border-emerald-700 px-2.5 py-1 text-xs font-medium text-emerald-800 disabled:opacity-50 dark:text-emerald-300"
                              >
                                {rowBusy === r.original.invoice_id ? "PROCESSING" : "RETRY AI READING"}
                              </button>
                            )}
                            {r.original.awaiting_confirmation && r.original.match_id != null && (
                              <button onClick={async () => { await api(`/api/matches/${r.original.match_id}/confirm`, { method: "POST" }); await refresh(); }} className="rounded-lg bg-emerald-700 px-2.5 py-1 text-xs font-medium text-white">Confirm</button>
                            )}
                            {r.original.awaiting_confirmation && r.original.match_id != null && <button onClick={async () => { await api(`/api/matches/${r.original.match_id}/reject`, { method: "POST" }); await refresh(); }} className="rounded-lg border border-zinc-300 px-2.5 py-1 text-xs dark:border-zinc-700">Reject</button>}
                          </span>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </div>

          {data.in_2b_no_bill.length > 0 && (
            <div>
              <h2 className="mb-2 font-medium">In 2B, no bill ({data.in_2b_no_bill.length})</h2>
              <p className="mb-2 text-sm text-zinc-600 dark:text-zinc-400">Your suppliers reported these to you, but no bill for them was uploaded this month.</p>
              <ul className="divide-y divide-zinc-200 rounded-xl border border-zinc-200 dark:divide-zinc-800 dark:border-zinc-800">
                {data.in_2b_no_bill.map((r) => (
                  <li key={r.row_id} className="flex flex-wrap items-center justify-between gap-2 p-3 text-sm">
                    <span>
                      <span className="font-medium">{r.invoice_no}</span> · {r.supplier_name} · {r.invoice_date}
                    </span>
                    <span className="flex items-center gap-2">
                      {money(r.total)}
                      {!r.itc_available && <span className="rounded-full bg-zinc-200 px-2 py-0.5 text-xs dark:bg-zinc-800">ITC not available{r.reason ? `: ${r.reason}` : ""}</span>}
                    </span>
                  </li>
                ))}
              </ul>
            </div>
          )}
        </>
      )}

      {open && <BillDetail key={open.invoice_id} item={open} onClose={() => setOpenId(null)} onChanged={refresh} />}
    </section>
  );
}
