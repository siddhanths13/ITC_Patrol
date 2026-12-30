"use client";

import { useEffect, useState } from "react";
import { useSearchParams } from "next/navigation";
import { api, ApiError } from "@/lib/api";

type View = "gmail" | "drafts" | "sent" | "history";
type GmailStatus = { connected: boolean; account_label: string | null; connected_at: string | null; scope: string | null };
type Draft = { id: number; supplier_id: number | null; supplier_gstin: string; supplier_email: string; invoice_id: number; discrepancy_type: string; discrepancy_period: string; subject: string; body: string; status: string; gmail_message_id: string | null; created_at: string; sent_at: string | null; approved_by?: number | null; approved_at?: string | null };
type HistoryRow = Draft & { resolution: Record<string, unknown> | null };

const views: { id: View; label: string }[] = [
  { id: "gmail", label: "Gmail integration" },
  { id: "drafts", label: "Pending drafts" },
  { id: "sent", label: "Sent emails" },
  { id: "history", label: "Communication history" },
];

export function CommunicationCenter() {
  const search = useSearchParams();
  const [view, setView] = useState<View>("gmail");
  const [gmailStatus, setGmailStatus] = useState<GmailStatus | null>(null);
  const [drafts, setDrafts] = useState<Draft[]>([]);
  const [history, setHistory] = useState<HistoryRow[]>([]);
  const [selectedId, setSelectedId] = useState<number | null>(null);
  const [editing, setEditing] = useState(false);
  const [form, setForm] = useState({ subject: "", body: "" });
  const [accountLabel, setAccountLabel] = useState("");
  const [notice, setNotice] = useState("");
  const [busy, setBusy] = useState(false);

  const selected = drafts.find((draft) => draft.id === selectedId) ?? null;

  async function load() {
    try {
      const [gmailData, draftData, historyData] = await Promise.all([
        api<GmailStatus>("/api/gmail/status"),
        api<Draft[]>("/api/communications/drafts"),
        api<HistoryRow[]>("/api/communications/history"),
      ]);
      setGmailStatus(gmailData);
      setDrafts(draftData);
      setHistory(historyData);
      if (search.get("gmail") === "connected") setNotice("Gmail is connected. Supplier messages still require your approval before sending.");
      const draftQuery = Number(search.get("draft"));
      if (draftQuery && draftData.some((draft) => draft.id === draftQuery)) setSelectedId(draftQuery);
    } catch (error) {
      setNotice(error instanceof ApiError ? error.message : "Could not load supplier communication data.");
    }
  }

  useEffect(() => {
    let active = true;
    async function initialLoad() {
      try {
        const [gmailData, draftData, historyData] = await Promise.all([
          api<GmailStatus>("/api/gmail/status"),
          api<Draft[]>("/api/communications/drafts"),
          api<HistoryRow[]>("/api/communications/history"),
        ]);
        if (!active) return;
        setGmailStatus(gmailData);
        setDrafts(draftData);
        setHistory(historyData);
        const viewQuery = search.get("view");
        if (viewQuery === "gmail" || viewQuery === "drafts" || viewQuery === "sent" || viewQuery === "history") setView(viewQuery);
        if (search.get("gmail") === "connected") setNotice("Gmail is connected. Supplier messages still require your approval before sending.");
        const draftQuery = Number(search.get("draft"));
        if (draftQuery && draftData.some((draft) => draft.id === draftQuery)) setSelectedId(draftQuery);
      } catch (error) {
        if (active) setNotice(error instanceof ApiError ? error.message : "Could not load supplier communication data.");
      }
    }
    void initialLoad();
    return () => { active = false; };
  }, [search]);

  async function connect() {
    const query = accountLabel.trim() ? `?account_label=${encodeURIComponent(accountLabel.trim())}` : "";
    window.location.assign(new URL(`/api/gmail/connect${query}`, window.location.origin).toString());
  }

  async function disconnect() {
    setBusy(true);
    try {
      await api("/api/gmail/disconnect", { method: "POST" });
      setNotice("Gmail connection removed.");
      await load();
    } catch (error) { setNotice(error instanceof ApiError ? error.message : "Could not disconnect Gmail."); }
    finally { setBusy(false); }
  }

  async function saveDraft() {
    if (!selected) return;
    setBusy(true);
    try {
      await api(`/api/communications/${selected.id}`, { method: "PATCH", json: form });
      setEditing(false);
      setNotice("Draft updated.");
      await load();
    } catch (error) { setNotice(error instanceof ApiError ? error.message : "Could not save draft."); }
    finally { setBusy(false); }
  }

  async function sendDraft() {
    if (!selected) return;
    setBusy(true);
    setNotice("");
    try {
      const result = await api<Draft>(`/api/communications/${selected.id}/send`, { method: "POST" });
      setNotice(`Email sent successfully. Gmail message ID: ${result.gmail_message_id}`);
      setSelectedId(null);
      await load();
    } catch (error) { setNotice(error instanceof ApiError ? error.message : "Could not send this email."); await load(); }
    finally { setBusy(false); }
  }

  async function discardDraft() {
    if (!selected) return;
    setBusy(true);
    try {
      await api(`/api/communications/${selected.id}/discard`, { method: "POST" });
      setSelectedId(null);
      setNotice("Draft discarded.");
      await load();
    } catch (error) { setNotice(error instanceof ApiError ? error.message : "Could not discard draft."); }
    finally { setBusy(false); }
  }

  function openDraft(draft: Draft) {
    setSelectedId(draft.id);
    setForm({ subject: draft.subject, body: draft.body });
    setEditing(false);
  }

  const currentList = view === "sent" ? history.filter((row) => row.status === "SENT") : view === "history" ? history : drafts;

  return (
    <section className="space-y-5">
      <header><h1 className="text-xl font-semibold">Supplier communication</h1><p className="mt-1 text-sm text-zinc-600 dark:text-zinc-400">Review discrepancy emails prepared from stored invoice and GSTR-2B records. Nothing is sent without your approval.</p></header>
      <nav className="flex flex-wrap gap-1 border-b border-zinc-200 dark:border-zinc-800" aria-label="Supplier communication sections">
        {views.map((item) => <button key={item.id} onClick={() => { setView(item.id); setSelectedId(null); }} aria-current={view === item.id ? "page" : undefined} className={`border-b-2 px-3 py-2 text-sm ${view === item.id ? "border-emerald-700 font-medium text-emerald-800" : "border-transparent text-zinc-600 dark:text-zinc-400"}`}>{item.label}</button>)}
      </nav>
      {notice && <p role="status" className="text-sm text-zinc-700 dark:text-zinc-300">{notice}</p>}

      {view === "gmail" && (
        <section className="max-w-2xl space-y-4">
          <h2 className="font-medium">Gmail send-only connection</h2>
          <p className="text-sm text-zinc-600 dark:text-zinc-400">Google grants only the Gmail send permission. ITC Patrol does not read your inbox or ask for your Gmail password.</p>
          {gmailStatus?.connected ? (
            <div className="flex flex-wrap items-center justify-between gap-3 border-y border-zinc-200 py-4 dark:border-zinc-800">
              <div><p className="font-medium">Connected account: {gmailStatus.account_label || "Google account"}</p><p className="text-xs text-zinc-500">Connected {gmailStatus.connected_at ? new Date(gmailStatus.connected_at).toLocaleString() : ""} · send-only permission</p></div>
              <button disabled={busy} onClick={() => void disconnect()} className="rounded-md border border-zinc-300 px-3 py-2 text-sm dark:border-zinc-700">Disconnect Gmail</button>
            </div>
          ) : (
            <div className="space-y-3 border-y border-zinc-200 py-4 dark:border-zinc-800">
              <label className="block max-w-sm text-sm">Google account label (optional)<input type="email" value={accountLabel} onChange={(event) => setAccountLabel(event.target.value)} placeholder="accounts@yourbusiness.com" className="mt-1 w-full rounded-md border border-zinc-300 bg-white px-3 py-2 dark:border-zinc-700 dark:bg-zinc-900" /></label>
              <button onClick={() => void connect()} className="rounded-md bg-emerald-700 px-4 py-2 text-sm font-medium text-white">Connect Gmail</button>
              <p className="text-xs text-zinc-500">Google Cloud OAuth must be configured by the administrator. The account label is not used as proof of identity.</p>
            </div>
          )}
        </section>
      )}

      {(view === "drafts" || view === "sent" || view === "history") && (
        <div className="grid gap-5 lg:grid-cols-[minmax(16rem,0.8fr)_minmax(22rem,1.2fr)]">
          <ul className="divide-y divide-zinc-200 border-y border-zinc-200 dark:divide-zinc-800 dark:border-zinc-800">
            {currentList.map((item) => <li key={item.id}><button onClick={() => openDraft(item)} className={`w-full px-2 py-3 text-left ${selectedId === item.id ? "bg-emerald-50 dark:bg-emerald-950/30" : ""}`}><span className="flex items-center justify-between gap-2"><span className="truncate font-medium">{item.supplier_gstin}</span><span className="text-xs text-zinc-500">{item.status}</span></span><span className="mt-1 block truncate text-sm">{item.subject}</span><span className="mt-1 block text-xs text-zinc-500">Invoice #{item.invoice_id} · {item.discrepancy_type} · {item.discrepancy_period}</span></button></li>)}
            {!currentList.length && <li className="py-8 text-center text-sm text-zinc-500">No communications in this view.</li>}
          </ul>
          {selected ? (
            <article className="min-w-0 space-y-3">
              <div className="flex flex-wrap items-start justify-between gap-2"><div><h2 className="font-medium">{selected.discrepancy_type === "mismatch" ? "Mismatched invoice" : "Missing invoice"} · #{selected.invoice_id}</h2><p className="text-xs text-zinc-500">{selected.supplier_gstin} · {selected.discrepancy_period}</p></div><span className="text-xs text-zinc-500">{selected.status}</span></div>
              <label className="block text-sm">To<input readOnly value={selected.supplier_email} className="mt-1 w-full rounded-md border border-zinc-300 bg-zinc-50 px-3 py-2 dark:border-zinc-700 dark:bg-zinc-900" /></label>
              <label className="block text-sm">Subject<input readOnly={!editing} value={editing ? form.subject : selected.subject} onChange={(event) => setForm({ ...form, subject: event.target.value })} className="mt-1 w-full rounded-md border border-zinc-300 bg-white px-3 py-2 dark:border-zinc-700 dark:bg-zinc-900" /></label>
              <label className="block text-sm">Email body<textarea readOnly={!editing} rows={16} value={editing ? form.body : selected.body} onChange={(event) => setForm({ ...form, body: event.target.value })} className="mt-1 w-full resize-y rounded-md border border-zinc-300 bg-white px-3 py-2 text-sm leading-6 dark:border-zinc-700 dark:bg-zinc-900" /></label>
              {view !== "sent" && selected.status !== "CANCELLED" && (
                <div className="flex flex-wrap gap-2">
                  {editing ? <><button disabled={busy} onClick={() => void saveDraft()} className="rounded-md bg-emerald-700 px-3 py-2 text-sm font-medium text-white">Save edits</button><button onClick={() => { setEditing(false); setForm({ subject: selected.subject, body: selected.body }); }} className="rounded-md border border-zinc-300 px-3 py-2 text-sm dark:border-zinc-700">Cancel edit</button></> : <button disabled={busy} onClick={() => { setForm({ subject: selected.subject, body: selected.body }); setEditing(true); }} className="rounded-md border border-zinc-300 px-3 py-2 text-sm dark:border-zinc-700">Edit email</button>}
                  <button disabled={busy || !gmailStatus?.connected || editing || selected.status === "SENT"} onClick={() => void sendDraft()} className="rounded-md bg-emerald-700 px-3 py-2 text-sm font-medium text-white disabled:opacity-50">SEND EMAIL</button>
                  <button disabled={busy || editing} onClick={() => void discardDraft()} className="rounded-md border border-zinc-300 px-3 py-2 text-sm dark:border-zinc-700">DISCARD</button>
                </div>
              )}
              {selected.status === "SENT" && <p className="text-sm text-emerald-700">Sent {selected.sent_at ? new Date(selected.sent_at).toLocaleString() : ""} · approved by user #{selected.approved_by ?? "—"} · Gmail ID {selected.gmail_message_id}</p>}
              {"resolution" in selected && Boolean(selected.resolution) && <details className="rounded-md border border-emerald-200 p-3 text-sm dark:border-emerald-900"><summary className="cursor-pointer font-medium">Resolution evidence attached</summary><pre className="mt-2 overflow-auto whitespace-pre-wrap text-xs">{JSON.stringify(selected.resolution, null, 2)}</pre></details>}
            </article>
          ) : <p className="py-8 text-sm text-zinc-500">Select an email to preview its complete message.</p>}
        </div>
      )}
    </section>
  );
}
