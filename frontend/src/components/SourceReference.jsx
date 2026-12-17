import { useState } from "react";
import { ChevronDown, FileText, Layers } from "lucide-react";

export default function SourceReference({ sources }) {
  const [open, setOpen] = useState(false);

  if (!sources?.length) return null;

  return (
    <div className="mt-3 border-t border-slate-100 pt-3">
      <button
        type="button"
        onClick={() => setOpen((value) => !value)}
        aria-expanded={open}
        className="flex w-full items-center justify-between gap-2 rounded-lg px-1 py-1 text-left text-xs font-semibold text-slate-600 transition hover:text-ink"
      >
        <span className="flex items-center gap-1.5">
          <Layers className="h-3.5 w-3.5 text-slate-400" />
          Sources
          <span className="rounded-full bg-slate-100 px-1.5 py-0.5 text-[10px] font-semibold text-slate-500">
            {sources.length}
          </span>
        </span>
        <ChevronDown
          className={`h-4 w-4 text-slate-400 transition-transform ${
            open ? "rotate-180" : ""
          }`}
        />
      </button>

      {open && (
        <ul className="mt-2 space-y-2">
          {sources.map((source) => (
            <li
              key={`${source.document_id}-${source.page}-${source.filename}`}
              className="rounded-lg border border-slate-200 bg-slate-50/70 px-3 py-2.5 transition hover:border-accent-300 hover:bg-accent-50/40"
            >
              <div className="flex items-start justify-between gap-3">
                <div className="flex min-w-0 items-center gap-1.5">
                  <FileText className="h-3.5 w-3.5 shrink-0 text-slate-400" />
                  <p
                    className="truncate text-xs font-semibold text-slate-700"
                    title={source.filename}
                  >
                    {source.filename}
                  </p>
                </div>
                <span className="shrink-0 rounded-md bg-accent-50 px-1.5 py-0.5 text-[10px] font-semibold text-accent-700 ring-1 ring-inset ring-accent-200">
                  Page {source.page}
                </span>
              </div>
              {source.snippet && (
                <p className="mt-1.5 line-clamp-3 text-[11px] leading-relaxed text-slate-500">
                  {source.snippet}
                </p>
              )}
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}
