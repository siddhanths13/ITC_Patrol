"use client";

import { useCallback, useEffect, useState } from "react";
import { useDropzone } from "react-dropzone";
import { api, ApiError } from "@/lib/api";

type Bill = { id: number; original_name: string; content_type: string; read_status: string };
type BillResult = { name: string; outcome: "saved" | "duplicate" | "rejected"; message: string; bill: Bill | null };
type Status = {
  month: string;
  bills: number;
  gstr2b: { original_name: string; kind: string; uploaded_at: string } | null;
  unlocked: boolean;
  missing: string[];
};

const STATUS_LABEL: Record<string, string> = {
  uploaded: "Uploaded",
  reading: "Reading",
  read: "Read",
  needs_retake: "Needs retake (blurry)",
  unread: "Not read - enter by hand",
};

function previousMonth(): string {
  const d = new Date();
  d.setDate(1);
  d.setMonth(d.getMonth() - 1);
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}`;
}

const MB = 1024 * 1024;

export function UploadView() {
  const [month, setMonth] = useState(previousMonth);
  const [bills, setBills] = useState<Bill[]>([]);
  const [status, setStatus] = useState<Status | null>(null);
  const [notes, setNotes] = useState<{ ok: boolean; text: string }[]>([]);
  const [busy, setBusy] = useState(false);
  const [loadError, setLoadError] = useState("");

  const load = useCallback(
    (m: string) => Promise.all([api<Bill[]>(`/api/months/${m}/bills`), api<Status>(`/api/months/${m}/status`)]),
    [],
  );

  const refresh = useCallback(
    async (m: string) => {
      try {
        const [b, s] = await load(m);
        setBills(b);
        setStatus(s);
        setLoadError("");
      } catch (e) {
        setLoadError(e instanceof ApiError ? e.message : "Could not reach the server.");
      }
    },
    [load],
  );

  useEffect(() => {
    if (!/^\d{4}-\d{2}$/.test(month)) return;
    let stale = false;
    load(month)
      .then(([b, s]) => {
        if (stale) return;
        setBills(b);
        setStatus(s);
        setLoadError("");
      })
      .catch((e) => {
        if (!stale) setLoadError(e instanceof ApiError ? e.message : "Could not reach the server.");
      });
    return () => {
      stale = true;
    };
  }, [month, load]);

  // Bills are read in the background: keep refreshing until none is still being read.
  const stillReading = bills.some((b) => b.read_status === "reading");
  useEffect(() => {
    if (!stillReading) return;
    const t = setTimeout(() => refresh(month), 2000);
    return () => clearTimeout(t);
  }, [stillReading, bills, month, refresh]);

  const onBills = useCallback(
    async (accepted: File[]) => {
      if (!accepted.length) return;
      setBusy(true);
      try {
        const form = new FormData();
        accepted.forEach((f) => form.append("files", f));
        const results = await api<BillResult[]>(`/api/months/${month}/bills`, { method: "POST", body: form });
        setNotes(
          results.map((r) => ({
            ok: r.outcome === "saved",
            text: r.outcome === "saved" ? `${r.name}: uploaded` : `${r.name}: ${r.outcome === "duplicate" ? "duplicate - " : ""}${r.message}`,
          })),
        );
        await refresh(month);
      } catch (e) {
        setNotes([{ ok: false, text: e instanceof ApiError ? e.message : "Upload failed." }]);
      } finally {
        setBusy(false);
      }
    },
    [month, refresh],
  );

  const onGstr2b = useCallback(
    async (accepted: File[]) => {
      if (!accepted.length) return;
      setBusy(true);
      try {
        const form = new FormData();
        form.append("file", accepted[0]);
        await api<Status>(`/api/months/${month}/gstr2b`, { method: "PUT", body: form });
        setNotes([{ ok: true, text: `GSTR-2B ${accepted[0].name}: saved` }]);
        await refresh(month);
      } catch (e) {
        setNotes([{ ok: false, text: e instanceof ApiError ? e.message : "Upload failed." }]);
      } finally {
        setBusy(false);
      }
    },
    [month, refresh],
  );

  const billZone = useDropzone({
    onDrop: onBills,
    // No camera control, and no `capture` attribute: on a phone the picker opens the gallery/files.
    accept: { "image/jpeg": [".jpg", ".jpeg"], "image/png": [".png"], "application/pdf": [".pdf"] },
    maxSize: 10 * MB,
    onDropRejected: (rej) =>
      setNotes(rej.map((r) => ({ ok: false, text: `${r.file.name}: ${r.errors[0]?.code === "file-too-large" ? "larger than 10 MB" : "only JPG, PNG or PDF"}` }))),
    disabled: busy,
  });
  const gstrZone = useDropzone({
    onDrop: onGstr2b,
    accept: { "application/json": [".json"], "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet": [".xlsx"] },
    multiple: false,
    maxSize: 10 * MB,
    onDropRejected: (rej) => setNotes(rej.map((r) => ({ ok: false, text: `${r.file.name}: GSTR-2B must be .xlsx or .json` }))),
    disabled: busy,
  });

  const zone = "cursor-pointer rounded-xl border-2 border-dashed border-zinc-300 px-4 py-8 text-center text-sm dark:border-zinc-700";
  const zoneActive = "border-emerald-600 bg-emerald-50 dark:bg-emerald-950/30";

  return (
    <section className="space-y-6">
      <div className="flex flex-wrap items-end justify-between gap-3">
        <h1 className="text-xl font-semibold">Upload</h1>
        <label className="text-sm font-medium">
          Month
          <input
            type="month"
            value={month}
            onChange={(e) => {
              setMonth(e.target.value);
              setNotes([]);
            }}
            className="ml-2 rounded-lg border border-zinc-300 bg-white px-3 py-2 dark:border-zinc-700 dark:bg-zinc-900"
          />
        </label>
      </div>

      {loadError && <p role="alert" className="text-sm text-red-700">{loadError}</p>}

      {status && (
        <p
          role="status"
          className={`rounded-lg px-3 py-2 text-sm ${status.unlocked ? "bg-emerald-50 text-emerald-900 dark:bg-emerald-950 dark:text-emerald-100" : "bg-amber-50 text-amber-900 dark:bg-amber-950 dark:text-amber-100"}`}
        >
          {status.unlocked
            ? "Both are uploaded. The dashboard and emails are unlocked for this month."
            : `Dashboard and emails are locked. Still missing: ${status.missing.join(" and ")}.`}
        </p>
      )}

      <div>
        <h2 className="mb-2 font-medium">Bills</h2>
        <div {...billZone.getRootProps({ className: `${zone} ${billZone.isDragActive ? zoneActive : ""}` })}>
          <input {...billZone.getInputProps()} />
          <p className="font-medium">{billZone.isDragActive ? "Drop the bills here" : "Tap to choose bills, or drag them here"}</p>
          <p className="mt-1 text-zinc-500">JPG, PNG or PDF, up to 10 MB each</p>
        </div>
      </div>

      <div>
        <h2 className="mb-2 font-medium">GSTR-2B</h2>
        <div {...gstrZone.getRootProps({ className: `${zone} ${gstrZone.isDragActive ? zoneActive : ""}` })}>
          <input {...gstrZone.getInputProps()} />
          <p className="font-medium">
            {status?.gstr2b ? `Current file: ${status.gstr2b.original_name}` : "Tap to choose the GSTR-2B file"}
          </p>
          <p className="mt-1 text-zinc-500">Excel or JSON from the GST portal. {status?.gstr2b ? "Choosing another replaces it." : ""}</p>
        </div>
      </div>

      {notes.length > 0 && (
        <ul className="space-y-1 text-sm" aria-live="polite">
          {notes.map((n, i) => (
            <li key={i} className={n.ok ? "text-emerald-700 dark:text-emerald-400" : "text-red-700 dark:text-red-400"}>
              {n.text}
            </li>
          ))}
        </ul>
      )}

      <div>
        <h2 className="mb-2 font-medium">Bills this month ({bills.length})</h2>
        {bills.length === 0 ? (
          <p className="text-sm text-zinc-500">No bills yet.</p>
        ) : (
          <ul className="divide-y divide-zinc-200 rounded-xl border border-zinc-200 dark:divide-zinc-800 dark:border-zinc-800">
            {bills.map((b) => (
              <li key={b.id} className="flex items-center gap-3 p-3">
                {b.content_type.startsWith("image/") ? (
                  // eslint-disable-next-line @next/next/no-img-element
                  <img src={`/api/bills/${b.id}/file`} alt="" className="h-12 w-12 rounded object-cover" />
                ) : (
                  <span className="flex h-12 w-12 items-center justify-center rounded bg-zinc-100 text-xs font-medium dark:bg-zinc-800">PDF</span>
                )}
                <span className="min-w-0 flex-1 text-sm">
                  <span className="block truncate">{b.original_name}</span>
                  {b.read_status === "needs_retake" && <span className="block text-xs text-red-700 dark:text-red-400">Too blurry to read. Please upload a clearer photo.</span>}
                  {b.read_status === "unread" && <span className="block text-xs text-amber-700 dark:text-amber-400">Could not be read automatically. Open it on the Dashboard to enter the fields.</span>}
                </span>
                <span className="shrink-0 rounded-full bg-zinc-100 px-2.5 py-1 text-xs dark:bg-zinc-800">
                  {STATUS_LABEL[b.read_status] ?? b.read_status}
                </span>
              </li>
            ))}
          </ul>
        )}
      </div>
    </section>
  );
}
