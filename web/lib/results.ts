export type Compared = { field: string; bill: string; gstr2b: string; same: boolean };

export type ResultItem = {
  invoice_id: number;
  original_name: string;
  content_type: string;
  supplier_name: string | null;
  supplier_gstin: string | null;
  buyer_gstin: string | null;
  invoice_no: string | null;
  invoice_date: string | null;
  bill_total: string | null;
  taxable: string | null;
  igst: string | null;
  cgst: string | null;
  sgst: string | null;
  cess: string | null;
  gstr2b_total: string | null;
  status: string;
  tier: string;
  explanation: string;
  compared: Compared[];
  match_id: number | null;
  awaiting_confirmation: boolean;
  suggested_gstin: string | null;
  claimable: boolean;
  claimable_amount: string;
  read_status: string;
  retry_eligible: boolean;
  reading_history: { at: string; status: string; message: string }[];
  doubtful: string[];
  suggestions: Record<string, string | null>;
  read_notes: string[];
  resolution: {
    source_month: string;
    source_status: string;
    resolution_month: string;
    resolved_at: string;
    original_amount: string | null;
    invoice_amount: string | null;
    corrected_amount: string | null;
    evidence: Record<string, unknown>;
  } | null;
};

export type NoBillRow = {
  row_id: number;
  supplier_name: string;
  supplier_gstin: string;
  invoice_no: string;
  invoice_date: string;
  total: string;
  itc_available: boolean;
  reason: string;
};

export type Results = {
  month: string;
  summary: Record<string, { count: number; total: string }>;
  claimable_itc: string;
  items: ResultItem[];
  in_2b_no_bill: NoBillRow[];
};

export const STATUS_ORDER = ["matched", "likely_match", "mismatch", "resolved_mismatch", "reported_later", "pending", "missing", "itc_blocked", "needs_review"] as const;

export const STATUS_LABEL: Record<string, string> = {
  matched: "Matched",
  likely_match: "Likely match",
  mismatch: "Unresolved mismatch",
  resolved_mismatch: "Resolved mismatch",
  reported_later: "Reported later",
  pending: "Pending",
  missing: "Missing",
  itc_blocked: "ITC blocked",
  needs_review: "Needs review",
};

export function readingStatusLabel(item: Pick<ResultItem, "read_status" | "retry_eligible" | "doubtful">): string {
  if (item.read_status === "reading") return "PROCESSING";
  if (item.read_status === "uploaded") return "WAITING FOR AI";
  if (item.read_status === "unread" || item.read_status === "needs_retake") return "READING FAILED";
  if (item.retry_eligible || item.doubtful.length > 0) return "NEEDS REVIEW";
  return "READ SUCCESSFULLY";
}

// Colour is never the only signal: every chip also carries its label.
export const STATUS_STYLE: Record<string, string> = {
  matched: "bg-emerald-100 text-emerald-900 dark:bg-emerald-950 dark:text-emerald-200",
  likely_match: "bg-sky-100 text-sky-900 dark:bg-sky-950 dark:text-sky-200",
  mismatch: "bg-red-100 text-red-900 dark:bg-red-950 dark:text-red-200",
  resolved_mismatch: "bg-emerald-100 text-emerald-900 dark:bg-emerald-950 dark:text-emerald-200",
  reported_later: "bg-sky-100 text-sky-900 dark:bg-sky-950 dark:text-sky-200",
  pending: "bg-amber-100 text-amber-900 dark:bg-amber-950 dark:text-amber-200",
  missing: "bg-orange-100 text-orange-900 dark:bg-orange-950 dark:text-orange-200",
  itc_blocked: "bg-zinc-200 text-zinc-900 dark:bg-zinc-800 dark:text-zinc-200",
  needs_review: "bg-violet-100 text-violet-900 dark:bg-violet-950 dark:text-violet-200",
};

export const TIER_TEXT: Record<string, string> = {
  "1": "Tier 1: GSTIN + invoice number + date",
  "1b": "Tier 1b: GSTIN + invoice number (amount or date differs)",
  "2": "Tier 2: GSTIN + amount + date (invoice number unreadable)",
  "3": "Tier 3: supplier name + amount + date (GSTIN unreadable)",
  "4": "Tier 4: amount + date only (weak)",
  "5": "Tier 5: no match found",
  "-": "Not compared yet",
};

const inr = new Intl.NumberFormat("en-IN", { style: "currency", currency: "INR" });
export const money = (v: string | null | undefined) => (v == null || v === "" ? "—" : inr.format(Number(v)));

export function previousMonth(): string {
  const d = new Date();
  d.setDate(1);
  d.setMonth(d.getMonth() - 1);
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}`;
}
