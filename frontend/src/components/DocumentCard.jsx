import {
  AlertTriangle,
  FileText,
  Loader2,
  RefreshCw,
  Trash2,
  Users,
} from "lucide-react";

const STATUS_STYLES = {
  completed: {
    label: "Indexed",
    className: "bg-emerald-50 text-emerald-700 ring-emerald-600/10",
  },
  no_text: {
    label: "No text found",
    className: "bg-amber-50 text-amber-700 ring-amber-600/10",
  },
  failed: {
    label: "Failed",
    className: "bg-red-50 text-red-700 ring-red-600/10",
  },
};

const OCR_STYLES = {
  completed: {
    label: "OCR used",
    className: "bg-indigo-50 text-indigo-700 ring-indigo-600/10",
  },
  partial: {
    label: "Partial OCR",
    className: "bg-amber-50 text-amber-700 ring-amber-600/10",
  },
  no_text: {
    label: "No readable text",
    className: "bg-amber-50 text-amber-700 ring-amber-600/10",
  },
  unavailable: {
    label: "OCR unavailable",
    className: "bg-slate-100 text-slate-600 ring-slate-500/10",
  },
  failed: {
    label: "OCR failed",
    className: "bg-red-50 text-red-700 ring-red-600/10",
  },
};

const OCR_UPLOAD_NOTES = {
  completed: "OCR read the scanned pages.",
  partial: "OCR read some scanned pages. Check the page warnings.",
  no_text: "OCR found no readable text.",
  unavailable: "OCR was not available for scanned pages.",
  failed: "OCR could not read scanned pages.",
};

export function ocrUploadNote(status) {
  return OCR_UPLOAD_NOTES[status] || "";
}

function formatDate(value) {
  if (!value) return null;
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return null;
  return date.toLocaleDateString(undefined, {
    day: "numeric",
    month: "short",
    year: "numeric",
  });
}

export default function DocumentCard({
  document,
  onDelete,
  onReindex,
  onManageAccess,
  busy = false,
  compact = false,
}) {
  const hasActions = Boolean(onDelete || onReindex || onManageAccess);
  const status = STATUS_STYLES[document.status] || {
    label: document.status || "Unknown",
    className: "bg-slate-100 text-slate-600 ring-slate-500/10",
  };
  const date = formatDate(document.created_at);
  const warnings = document.ocr_warnings || [];
  const ocrStatus = document.ocr_status;
  const ocr = OCR_STYLES[ocrStatus];

  return (
    <article className="card-glow group flex h-full flex-col rounded-xl border border-slate-200 bg-white p-4 shadow-card">
      <div className="flex items-start gap-3">
        <span className="flex h-10 w-10 shrink-0 items-center justify-center rounded-lg bg-gradient-to-br from-accent-600 to-violet2 text-white shadow-md shadow-accent-600/20 transition-transform duration-300 group-hover:scale-105">
          <FileText className="h-5 w-5" />
        </span>
        <div className="min-w-0 flex-1">
          <h3
            className="truncate text-sm font-semibold text-ink"
            title={document.filename}
          >
            {document.filename}
          </h3>
          <div className="mt-1 flex flex-wrap items-center gap-x-2 gap-y-1 text-[11px] text-slate-500">
            <span>{document.total_pages} pages</span>
            <span className="text-slate-300">•</span>
            <span>{document.total_chunks} chunks</span>
            {date && (
              <>
                <span className="text-slate-300">•</span>
                <span>{date}</span>
              </>
            )}
          </div>
        </div>
        <div className="flex shrink-0 flex-col items-end gap-1">
          <span
            className={`rounded-full px-2 py-1 text-[10px] font-semibold ring-1 ring-inset ${status.className}`}
          >
            {status.label}
          </span>
          {ocr && (
            <span
              className={`rounded-full px-2 py-1 text-[10px] font-medium ring-1 ring-inset ${ocr.className}`}
            >
              {ocr.label}
            </span>
          )}
        </div>
      </div>

      {warnings.length > 0 && (
        <details className="mt-3 rounded-lg border border-amber-200 bg-amber-50/70 px-3 py-2 text-xs text-amber-800">
          <summary className="flex cursor-pointer list-none items-center gap-1.5 font-medium">
            <AlertTriangle className="h-3.5 w-3.5 shrink-0" />
            {warnings.length} page{warnings.length === 1 ? "" : "s"} need{warnings.length === 1 ? "s" : ""} attention
          </summary>
          <ul className="mt-2 space-y-1 border-t border-amber-200/70 pt-2">
            {warnings.map((warning) => (
              <li key={`${warning.page_number}-${warning.message}`}>
                Page {warning.page_number}: {warning.message}
              </li>
            ))}
          </ul>
        </details>
      )}

      {!compact && hasActions && (
        <div className="mt-3 flex flex-wrap items-center justify-end gap-2 border-t border-slate-100 pt-3">
          {onManageAccess && (
            <button
              type="button"
              onClick={() => onManageAccess(document)}
              disabled={busy}
              className="inline-flex items-center gap-1.5 rounded-lg px-2.5 py-1.5 text-xs font-semibold text-indigo-700 transition hover:bg-indigo-50 disabled:cursor-not-allowed disabled:opacity-50"
            >
              <Users className="h-3.5 w-3.5" />
              Assignments
            </button>
          )}
          {onReindex && (
            <button
              type="button"
              onClick={() => onReindex(document)}
              disabled={busy}
              className="inline-flex items-center gap-1.5 rounded-lg px-2.5 py-1.5 text-xs font-semibold text-slate-600 transition hover:bg-accent-50 hover:text-accent-700 disabled:cursor-not-allowed disabled:opacity-50"
            >
              {busy ? (
                <Loader2 className="h-3.5 w-3.5 animate-spin" />
              ) : (
                <RefreshCw className="h-3.5 w-3.5" />
              )}
              Reindex
            </button>
          )}
          {onDelete && (
            <button
              type="button"
              onClick={() => onDelete(document)}
              disabled={busy}
              className="inline-flex items-center gap-1.5 rounded-lg px-2.5 py-1.5 text-xs font-semibold text-slate-500 transition hover:bg-red-50 hover:text-red-700 disabled:cursor-not-allowed disabled:opacity-50"
            >
              <Trash2 className="h-3.5 w-3.5" />
              Delete
            </button>
          )}
        </div>
      )}
    </article>
  );
}
