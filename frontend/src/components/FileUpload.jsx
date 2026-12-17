import { useRef, useState } from "react";
import {
  CheckCircle2,
  FileText,
  Loader2,
  UploadCloud,
  XCircle,
} from "lucide-react";

import { uploadDocument } from "../services/api.js";
import { ocrUploadNote } from "./DocumentCard.jsx";
import { useToast } from "./Toast.jsx";

function formatBytes(bytes) {
  if (!Number.isFinite(bytes) || bytes <= 0) return "0 KB";
  if (bytes < 1024 * 1024) return `${Math.max(1, Math.round(bytes / 1024))} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
}

function makeId() {
  if (typeof crypto !== "undefined" && crypto.randomUUID) {
    return crypto.randomUUID();
  }
  return `${Date.now()}-${Math.random().toString(16).slice(2)}`;
}

function isPdf(file) {
  const nameIsPdf = file.name?.toLowerCase().endsWith(".pdf");
  const typeIsPdf = !file.type || file.type === "application/pdf";
  return nameIsPdf && typeIsPdf;
}

export default function FileUpload({ onUploaded }) {
  const inputRef = useRef(null);
  const uploadingRef = useRef(false);
  const [queue, setQueue] = useState([]);
  const [uploading, setUploading] = useState(false);
  const [dragActive, setDragActive] = useState(false);
  const { notify } = useToast();

  const updateEntry = (id, patch) => {
    setQueue((current) =>
      current.map((entry) => (entry.id === id ? { ...entry, ...patch } : entry))
    );
  };

  const startUpload = async (fileList) => {
    if (uploadingRef.current) {
      notify("Please wait for the current upload to finish.", "info");
      return;
    }

    const files = Array.from(fileList || []);
    if (!files.length) return;

    const accepted = [];
    for (const file of files) {
      if (!isPdf(file)) {
        notify(`${file.name} is not a PDF. Only PDF files are allowed.`, "error");
        continue;
      }
      if (file.size === 0) {
        notify(`${file.name} is empty.`, "error");
        continue;
      }
      accepted.push(file);
    }

    if (!accepted.length) return;

    const entries = accepted.map((file) => ({
      id: makeId(),
      file,
      progress: 0,
      status: "queued",
      message: "",
    }));

    setQueue((current) => [...current, ...entries]);
    setUploading(true);
    uploadingRef.current = true;
    let uploadedCount = 0;

    for (const entry of entries) {
      updateEntry(entry.id, { status: "uploading", progress: 0 });
      try {
        const result = await uploadDocument(entry.file, (progress) => {
          updateEntry(entry.id, { progress });
        });
        const ocrNote = ocrUploadNote(result.ocr_status);
        updateEntry(entry.id, {
          status: "done",
          progress: 100,
          message: `${result.total_pages} pages, ${result.total_chunks} chunks${
            ocrNote ? ` — ${ocrNote}` : ""
          }`,
        });
        uploadedCount += 1;
        notify(`${entry.file.name} uploaded and indexed.`, "success");
      } catch (error) {
        updateEntry(entry.id, {
          status: "error",
          message: error.message || "Upload failed.",
        });
        notify(error.message || `${entry.file.name} could not be uploaded.`, "error");
      }
    }

    setUploading(false);
    uploadingRef.current = false;
    if (uploadedCount > 0) onUploaded?.();
    if (inputRef.current) inputRef.current.value = "";
  };

  const onDrop = (event) => {
    event.preventDefault();
    setDragActive(false);
    startUpload(event.dataTransfer.files);
  };

  const clearFinished = () => {
    setQueue((current) =>
      current.filter((entry) => entry.status === "uploading" || entry.status === "queued")
    );
  };

  return (
    <section className="rounded-2xl border border-slate-200 bg-white p-5 shadow-card sm:p-6">
      <div className="flex flex-col gap-1 sm:flex-row sm:items-center sm:justify-between">
        <div>
          <h2 className="text-base font-semibold text-ink">Upload HR documents</h2>
          <p className="mt-1 text-sm text-slate-500">
            Add one or more PDF files. Each file is indexed for search.
          </p>
        </div>
        {queue.some((entry) => entry.status === "done" || entry.status === "error") &&
          !uploading && (
            <button
              type="button"
              onClick={clearFinished}
              className="self-start rounded-lg px-2.5 py-1.5 text-xs font-semibold text-slate-500 transition hover:bg-slate-100 hover:text-slate-700"
            >
              Clear finished
            </button>
          )}
      </div>

      <div
        className={`group/drop mt-5 flex flex-col items-center justify-center rounded-xl border-2 border-dashed px-5 py-9 text-center transition-all duration-200 ${
          dragActive
            ? "scale-[1.01] border-accent-500 bg-accent-50 shadow-glow"
            : "border-slate-200 bg-slate-50/60 hover:border-accent-300 hover:bg-accent-50/40"
        }`}
        onDragEnter={(event) => {
          event.preventDefault();
          setDragActive(true);
        }}
        onDragOver={(event) => {
          event.preventDefault();
          setDragActive(true);
        }}
        onDragLeave={(event) => {
          event.preventDefault();
          if (event.currentTarget.contains(event.relatedTarget)) return;
          setDragActive(false);
        }}
        onDrop={onDrop}
      >
        <span
          className={`flex h-14 w-14 items-center justify-center rounded-2xl bg-gradient-to-br from-accent-600 to-violet2 text-white shadow-lg shadow-accent-600/25 transition-transform duration-300 ${
            dragActive ? "scale-110 -rotate-6" : "group-hover/drop:-translate-y-0.5"
          }`}
        >
          <UploadCloud className="h-6 w-6" />
        </span>
        <p className="mt-3 text-sm font-medium text-slate-700">
          Drag and drop PDF files here
        </p>
        <p className="mt-1 text-xs text-slate-500">or select files from your computer</p>
        <button
          type="button"
          onClick={() => inputRef.current?.click()}
          disabled={uploading}
          className="btn-gradient mt-4 inline-flex items-center gap-2 rounded-lg px-4 py-2 text-sm font-semibold text-white shadow-sm disabled:cursor-not-allowed disabled:opacity-60"
        >
          {uploading ? (
            <Loader2 className="h-4 w-4 animate-spin" />
          ) : (
            <FileText className="h-4 w-4" />
          )}
          {uploading ? "Uploading…" : "Select PDF files"}
        </button>
        <input
          ref={inputRef}
          type="file"
          accept=".pdf,application/pdf"
          multiple
          className="sr-only"
          onChange={(event) => startUpload(event.target.files)}
          aria-label="Select PDF files to upload"
        />
        <p className="mt-3 text-[11px] text-slate-400">
          PDF only. The server accepts files up to 20 MB.
        </p>
      </div>

      {queue.length > 0 && (
        <ul className="mt-4 space-y-2.5">
          {queue.map((entry) => (
            <li
              key={entry.id}
              className="rounded-xl border border-slate-200 bg-white px-3.5 py-3"
            >
              <div className="flex items-start gap-3">
                <span className="mt-0.5 flex h-8 w-8 shrink-0 items-center justify-center rounded-lg bg-slate-100 text-slate-500">
                  {entry.status === "done" ? (
                    <CheckCircle2 className="h-4 w-4 text-emerald-600" />
                  ) : entry.status === "error" ? (
                    <XCircle className="h-4 w-4 text-red-600" />
                  ) : (
                    <FileText className="h-4 w-4" />
                  )}
                </span>
                <div className="min-w-0 flex-1">
                  <div className="flex items-center justify-between gap-3">
                    <p className="truncate text-sm font-medium text-slate-700">
                      {entry.file.name}
                    </p>
                    <span className="shrink-0 text-[11px] text-slate-400">
                      {formatBytes(entry.file.size)}
                    </span>
                  </div>
                  <p
                    className={`mt-0.5 text-[11px] ${
                      entry.status === "error" ? "text-red-600" : "text-slate-500"
                    }`}
                  >
                    {entry.status === "queued" && "Waiting…"}
                    {entry.status === "uploading" && `Uploading ${entry.progress}%`}
                    {entry.status === "done" && entry.message}
                    {entry.status === "error" && entry.message}
                  </p>
                  {(entry.status === "uploading" || (entry.status === "queued" && entry.progress > 0)) && (
                    <div className="mt-2 h-1.5 overflow-hidden rounded-full bg-slate-100">
                      <div
                        className="h-full rounded-full bg-gradient-to-r from-accent-600 via-violet2 to-cyan2 transition-[width] duration-200"
                        style={{ width: `${entry.progress}%` }}
                      />
                    </div>
                  )}
                </div>
              </div>
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}
