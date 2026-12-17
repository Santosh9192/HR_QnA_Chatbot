import { Files, RefreshCw } from "lucide-react";

import DocumentCard from "./DocumentCard.jsx";

function LoadingCards() {
  return (
    <div className="grid grid-cols-1 gap-4 sm:grid-cols-2" aria-label="Loading documents">
      {[0, 1, 2, 3].map((item) => (
        <div
          key={item}
          className="h-[132px] animate-pulse rounded-xl border border-slate-200 bg-white p-4"
        >
          <div className="flex gap-3">
            <div className="h-10 w-10 rounded-lg bg-slate-100" />
            <div className="flex-1 space-y-2">
              <div className="h-3.5 w-2/3 rounded bg-slate-100" />
              <div className="h-3 w-1/2 rounded bg-slate-100" />
            </div>
          </div>
          <div className="mt-5 h-3 w-1/3 rounded bg-slate-100" />
        </div>
      ))}
    </div>
  );
}

export default function DocumentList({
  documents,
  loading,
  error,
  onRetry,
  onDelete,
  onReindex,
  onManageAccess,
  busyId,
  emptyAction,
  emptyTitle = "No documents yet",
  emptyDescription = "Upload your first HR PDF to start asking questions about it.",
  columns = 2,
}) {
  if (loading) return <LoadingCards />;

  if (error) {
    return (
      <div className="rounded-xl border border-red-200 bg-red-50 p-5">
        <p className="text-sm font-medium text-red-800">The document list is unavailable.</p>
        <p className="mt-1 text-sm text-red-700">{error}</p>
        <button
          type="button"
          onClick={onRetry}
          className="mt-3 inline-flex items-center gap-2 rounded-lg border border-red-200 bg-white px-3 py-1.5 text-xs font-semibold text-red-700 transition hover:bg-red-50"
        >
          <RefreshCw className="h-3.5 w-3.5" />
          Try again
        </button>
      </div>
    );
  }

  if (!documents?.length) {
    return (
      <div className="flex flex-col items-center justify-center rounded-xl border border-dashed border-slate-300 bg-white px-6 py-12 text-center transition hover:border-accent-300">
        <span className="flex h-12 w-12 items-center justify-center rounded-2xl bg-gradient-to-br from-accent-50 to-slate-100 text-accent-600 ring-1 ring-inset ring-accent-100">
          <Files className="h-6 w-6" />
        </span>
        <h3 className="mt-3 text-sm font-semibold text-slate-700">
          {emptyTitle}
        </h3>
        <p className="mt-1 max-w-sm text-sm text-slate-500">{emptyDescription}</p>
        {emptyAction && <div className="mt-4">{emptyAction}</div>}
      </div>
    );
  }

  return (
    <div
      className={`grid grid-cols-1 gap-4 ${
        columns === 1 ? "" : "sm:grid-cols-2"
      }`}
    >
      {documents.map((document) => (
        <DocumentCard
          key={document.document_id}
          document={document}
          onDelete={onDelete}
          onReindex={onReindex}
          onManageAccess={onManageAccess}
          busy={busyId === document.document_id}
        />
      ))}
    </div>
  );
}
