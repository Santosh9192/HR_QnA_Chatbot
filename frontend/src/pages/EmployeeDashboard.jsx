import { useCallback, useEffect, useState } from "react";
import { Link, useOutletContext } from "react-router-dom";
import {
  ArrowRight,
  FileText,
  Files,
  Layers,
  MessageSquareText,
  RefreshCw,
  Sparkles,
} from "lucide-react";

import ChatWindow from "../components/ChatWindow.jsx";
import DocumentList from "../components/DocumentList.jsx";
import Header from "../components/Header.jsx";
import { useAuth } from "../context/AuthContext.jsx";
import { getDocuments } from "../services/api.js";

export default function EmployeeDashboard() {
  const { openSidebar } = useOutletContext();
  const { user } = useAuth();
  const [documents, setDocuments] = useState([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");

  const loadDocuments = useCallback(async ({ silent = false } = {}) => {
    if (!silent) setLoading(true);
    setError("");
    try {
      const data = await getDocuments();
      setDocuments(data.documents || []);
    } catch (loadError) {
      setError(loadError.message || "Could not load the HR documents.");
    } finally {
      if (!silent) setLoading(false);
    }
  }, []);

  useEffect(() => {
    loadDocuments();
  }, [loadDocuments]);

  const totalPages = documents.reduce(
    (total, document) => total + (document.total_pages || 0),
    0
  );
  const totalChunks = documents.reduce(
    (total, document) => total + (document.total_chunks || 0),
    0
  );
  const showNumbers = !loading && !error;

  return (
    <>
      <Header
        title="My HR Dashboard"
        description="Ask questions about all HR documents and see the exact source of each answer."
        onMenu={openSidebar}
        actions={
          <>
            <button
              type="button"
              onClick={() => loadDocuments()}
              disabled={loading}
              className="inline-flex items-center gap-2 rounded-lg border border-slate-200 bg-white px-3.5 py-2 text-sm font-semibold text-slate-700 shadow-sm transition hover:border-indigo-300 hover:bg-indigo-50 hover:text-indigo-700 disabled:opacity-60"
            >
              <RefreshCw className={`h-4 w-4 ${loading ? "animate-spin" : ""}`} />
              Refresh
            </button>
            <Link
              to="/documents"
              className="inline-flex items-center gap-2 rounded-lg bg-indigo-700 px-3.5 py-2 text-sm font-semibold text-white shadow-sm transition hover:bg-indigo-800"
            >
              <Files className="h-4 w-4" />
              HR documents
            </Link>
          </>
        }
      />

      <div className="space-y-6 px-4 py-6 sm:px-6 lg:px-8">
        <section className="rounded-2xl bg-indigo-800 px-6 py-6 text-white shadow-[0_20px_45px_-30px_rgba(49,46,129,0.8)] sm:px-8">
          <div className="flex flex-col gap-4 lg:flex-row lg:items-center lg:justify-between">
            <div className="max-w-2xl">
              <span className="inline-flex items-center gap-1.5 rounded-full bg-white/10 px-2.5 py-1 text-[10px] font-semibold uppercase tracking-[0.14em] text-indigo-100 ring-1 ring-inset ring-white/20">
                <Sparkles className="h-3 w-3" />
                Employee portal
              </span>
              <h2 className="mt-3 text-2xl font-semibold tracking-tight">
                Welcome back
              </h2>
              <p className="mt-1 text-sm text-indigo-100/85">{user?.email}</p>
              <p className="mt-2 max-w-xl text-sm leading-relaxed text-indigo-100/85">
                Your assistant answers only from the uploaded HR documents.
                Every answer shows its document and page source.
              </p>
            </div>
            <div className="flex flex-wrap gap-2">
              <a
                href="#policy-chat"
                className="inline-flex items-center gap-2 rounded-lg bg-white px-4 py-2.5 text-sm font-semibold text-indigo-800 transition hover:bg-indigo-50"
              >
                <MessageSquareText className="h-4 w-4" />
                Ask a question
              </a>
              <Link
                to="/chat"
                className="inline-flex items-center gap-2 rounded-lg border border-white/25 bg-white/10 px-4 py-2.5 text-sm font-semibold text-white transition hover:bg-white/20"
              >
                Open full chat
                <ArrowRight className="h-4 w-4" />
              </Link>
            </div>
          </div>
        </section>

        <section className="grid grid-cols-1 gap-4 sm:grid-cols-3">
          <div className="flex items-center gap-3 rounded-xl border border-slate-200 bg-white p-4 shadow-card">
            <span className="flex h-10 w-10 items-center justify-center rounded-lg bg-indigo-50 text-indigo-700">
              <Files className="h-5 w-5" />
            </span>
            <div>
              <p className="text-xs font-medium text-slate-500">Available documents</p>
              <p className="text-2xl font-semibold text-slate-900">
                {showNumbers ? documents.length : "—"}
              </p>
            </div>
          </div>
          <div className="flex items-center gap-3 rounded-xl border border-slate-200 bg-white p-4 shadow-card">
            <span className="flex h-10 w-10 items-center justify-center rounded-lg bg-indigo-50 text-indigo-700">
              <FileText className="h-5 w-5" />
            </span>
            <div>
              <p className="text-xs font-medium text-slate-500">Pages available</p>
              <p className="text-2xl font-semibold text-slate-900">
                {showNumbers ? totalPages.toLocaleString() : "—"}
              </p>
            </div>
          </div>
          <div className="flex items-center gap-3 rounded-xl border border-slate-200 bg-white p-4 shadow-card">
            <span className="flex h-10 w-10 items-center justify-center rounded-lg bg-indigo-50 text-indigo-700">
              <Layers className="h-5 w-5" />
            </span>
            <div>
              <p className="text-xs font-medium text-slate-500">Searchable chunks</p>
              <p className="text-2xl font-semibold text-slate-900">
                {showNumbers ? totalChunks.toLocaleString() : "—"}
              </p>
            </div>
          </div>
        </section>

        <div className="grid grid-cols-1 gap-6 xl:grid-cols-3">
          <section id="policy-chat" className="xl:col-span-2">
            <div className="mb-3">
              <h2 className="text-sm font-semibold text-ink">HR policy assistant</h2>
              <p className="text-xs text-slate-500">
                Answers use only the uploaded HR documents. Chat history stays in
                this browser session.
              </p>
            </div>
            <ChatWindow />
          </section>

          <aside>
            <div className="mb-3 flex items-center justify-between gap-2">
              <div>
                <h2 className="text-sm font-semibold text-ink">
                  Available HR documents
                </h2>
                <p className="text-xs text-slate-500">
                  All documents uploaded by HR or admin.
                </p>
              </div>
              <Link
                to="/documents"
                className="inline-flex shrink-0 items-center gap-1 text-xs font-semibold text-indigo-700 hover:text-indigo-600"
              >
                View all
                <ArrowRight className="h-3.5 w-3.5" />
              </Link>
            </div>
            <DocumentList
              documents={documents}
              loading={loading}
              error={error}
              onRetry={() => loadDocuments()}
              columns={1}
              emptyTitle="No documents available"
              emptyDescription="No HR documents are uploaded yet. They will appear here after an admin uploads them."
            />
          </aside>
        </div>
      </div>
    </>
  );
}
