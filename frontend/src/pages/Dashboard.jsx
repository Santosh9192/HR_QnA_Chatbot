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
  Upload,
} from "lucide-react";

import DocumentList from "../components/DocumentList.jsx";
import Header from "../components/Header.jsx";
import { getDocuments } from "../services/api.js";

const STAT_TONES = {
  indigo: {
    chip: "bg-gradient-to-br from-accent-600 to-violet2 text-white shadow-lg shadow-accent-600/25",
    halo: "bg-accent-500/10",
    bar: "from-accent-600 to-violet2",
  },
  cyan: {
    chip: "bg-gradient-to-br from-cyan-500 to-accent-600 text-white shadow-lg shadow-cyan-500/25",
    halo: "bg-cyan-500/10",
    bar: "from-cyan-400 to-accent-500",
  },
  violet: {
    chip: "bg-gradient-to-br from-fuchsia-500 to-violet2 text-white shadow-lg shadow-fuchsia-500/25",
    halo: "bg-fuchsia-500/10",
    bar: "from-fuchsia-400 to-violet2",
  },
};

function StatCard({ label, value, detail, icon: Icon, tone = "indigo" }) {
  const colors = STAT_TONES[tone] || STAT_TONES.indigo;

  return (
    <div className="card-glow group relative overflow-hidden rounded-2xl border border-slate-200 bg-white p-4 shadow-card sm:p-5">
      <div
        className={`pointer-events-none absolute -right-8 -top-8 h-24 w-24 rounded-full blur-2xl transition-opacity duration-300 group-hover:opacity-100 ${colors.halo} opacity-70`}
      />
      <div className="relative flex items-center justify-between">
        <span className="text-xs font-medium text-slate-500">{label}</span>
        <span
          className={`flex h-9 w-9 items-center justify-center rounded-xl transition-transform duration-300 group-hover:-rotate-6 group-hover:scale-110 ${colors.chip}`}
        >
          <Icon className="h-4 w-4" />
        </span>
      </div>
      <p className="relative mt-3 text-3xl font-semibold tracking-tight text-ink">
        {value}
      </p>
      <p className="relative mt-0.5 text-[11px] text-slate-400">{detail}</p>
      <span
        className={`absolute inset-x-0 bottom-0 h-0.5 origin-left scale-x-0 bg-gradient-to-r transition-transform duration-300 group-hover:scale-x-100 ${colors.bar}`}
      />
    </div>
  );
}

export default function Dashboard() {
  const { openSidebar } = useOutletContext();
  const [documents, setDocuments] = useState([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");

  const loadDocuments = useCallback(async () => {
    setLoading(true);
    setError("");
    try {
      const data = await getDocuments();
      setDocuments(data.documents || []);
    } catch (loadError) {
      setError(loadError.message || "Could not load the dashboard.");
    } finally {
      setLoading(false);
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
  const recent = documents.slice(0, 4);
  const showNumbers = !loading && !error;

  return (
    <>
      <Header
        title="Dashboard"
        description="A clear view of your HR knowledge base."
        onMenu={openSidebar}
        actions={
          <Link
            to="/documents"
            className="btn-gradient inline-flex items-center gap-2 rounded-lg px-3.5 py-2 text-sm font-semibold text-white shadow-sm"
          >
            <Upload className="h-4 w-4" />
            Upload document
          </Link>
        }
      />

      <div className="space-y-6 px-4 py-6 sm:px-6 lg:px-8">
        <section className="relative overflow-hidden rounded-3xl border border-white/10 bg-[#0b1024] px-6 py-8 text-white shadow-[0_30px_60px_-30px_rgba(49,46,129,0.7)] sm:px-8 sm:py-10">
          {/* Animated color glow */}
          <div className="pointer-events-none absolute inset-0">
            <div className="animate-aurora absolute -left-16 -top-24 h-72 w-72 rounded-full bg-accent-600/45 blur-3xl" />
            <div className="animate-aurora-slow absolute -right-10 top-0 h-72 w-72 rounded-full bg-violet2/40 blur-3xl" />
            <div className="animate-float absolute bottom-0 left-1/3 h-56 w-56 rounded-full bg-cyan2/25 blur-3xl" />
            <div className="absolute inset-0 opacity-[0.06] [background-image:linear-gradient(rgba(255,255,255,.6)_1px,transparent_1px),linear-gradient(90deg,rgba(255,255,255,.6)_1px,transparent_1px)] [background-size:32px_32px]" />
          </div>

          <div className="relative z-10 max-w-2xl">
            <span className="inline-flex items-center gap-1.5 rounded-full bg-white/10 px-2.5 py-1 text-[10px] font-semibold uppercase tracking-[0.14em] text-indigo-100 ring-1 ring-inset ring-white/20 backdrop-blur">
              <Sparkles className="h-3 w-3 text-cyan-200" />
              HR knowledge base
            </span>
            <h2 className="mt-4 text-2xl font-semibold tracking-tight sm:text-[2rem] sm:leading-tight">
              Welcome to your{" "}
              <span className="bg-gradient-to-r from-indigo-200 via-violet-200 to-cyan-200 bg-clip-text text-transparent">
                HR Policy Assistant
              </span>
            </h2>
            <p className="mt-2 max-w-xl text-sm leading-relaxed text-indigo-100/80">
              Upload your HR policy PDFs, then ask questions in plain language. Every
              answer comes from your documents, with the page it came from.
            </p>
            <div className="mt-6 flex flex-wrap gap-2.5">
              <Link
                to="/chat"
                className="group inline-flex items-center gap-2 rounded-lg bg-white px-4 py-2.5 text-sm font-semibold text-slate-900 shadow-lg shadow-black/20 transition hover:-translate-y-0.5 hover:bg-indigo-50"
              >
                <MessageSquareText className="h-4 w-4 text-accent-600" />
                Ask a question
                <ArrowRight className="h-3.5 w-3.5 transition-transform group-hover:translate-x-1" />
              </Link>
              <Link
                to="/documents"
                className="inline-flex items-center gap-2 rounded-lg border border-white/20 bg-white/5 px-4 py-2.5 text-sm font-semibold text-white backdrop-blur transition hover:-translate-y-0.5 hover:bg-white/15"
              >
                <Upload className="h-4 w-4" />
                Upload documents
              </Link>
            </div>
          </div>

          <div className="pointer-events-none absolute -right-8 -top-10 hidden h-56 w-56 rounded-full border border-white/10 sm:block" />
          <div className="pointer-events-none absolute -bottom-20 right-16 hidden h-64 w-64 rounded-full border border-white/5 sm:block" />
        </section>

        <section className="grid grid-cols-1 gap-4 sm:grid-cols-3">
          <StatCard
            label="Documents"
            value={showNumbers ? documents.length : "—"}
            detail="PDFs in your library"
            icon={Files}
            tone="indigo"
          />
          <StatCard
            label="Pages indexed"
            value={showNumbers ? totalPages.toLocaleString() : "—"}
            detail="Across all uploaded PDFs"
            icon={FileText}
            tone="cyan"
          />
          <StatCard
            label="Searchable chunks"
            value={showNumbers ? totalChunks.toLocaleString() : "—"}
            detail="Passages used for retrieval"
            icon={Layers}
            tone="violet"
          />
        </section>

        <div className="grid grid-cols-1 gap-6 xl:grid-cols-3">
          <section className="xl:col-span-2">
            <div className="mb-3 flex items-center justify-between">
              <div>
                <h2 className="text-sm font-semibold text-ink">Recent documents</h2>
                <p className="text-xs text-slate-500">Your newest uploads first.</p>
              </div>
              <Link
                to="/documents"
                className="group inline-flex items-center gap-1 text-xs font-semibold text-accent-700 hover:text-accent-600"
              >
                View all
                <ArrowRight className="h-3.5 w-3.5 transition-transform group-hover:translate-x-0.5" />
              </Link>
            </div>
            <DocumentList
              documents={recent}
              loading={loading}
              error={error}
              onRetry={loadDocuments}
              columns={1}
              emptyAction={
                <Link
                  to="/documents"
                  className="btn-gradient inline-flex items-center gap-2 rounded-lg px-3.5 py-2 text-xs font-semibold text-white"
                >
                  <Upload className="h-3.5 w-3.5" />
                  Upload a PDF
                </Link>
              }
            />
          </section>

          <aside className="space-y-4">
            <div className="relative overflow-hidden rounded-2xl border border-slate-200 bg-white p-5 shadow-card">
              <div className="pointer-events-none absolute -right-10 -top-10 h-28 w-28 rounded-full bg-accent-500/10 blur-2xl" />
              <span className="relative flex h-10 w-10 items-center justify-center rounded-xl bg-gradient-to-br from-accent-600 to-violet2 text-white shadow-lg shadow-accent-600/25">
                <MessageSquareText className="h-[18px] w-[18px]" />
              </span>
              <h2 className="relative mt-3 text-sm font-semibold text-ink">
                Need a quick answer?
              </h2>
              <p className="relative mt-1 text-xs leading-relaxed text-slate-500">
                Ask about leave, holidays, working hours, remote work or attendance.
                Sources appear under each answer.
              </p>
              <Link
                to="/chat"
                className="group relative mt-4 inline-flex w-full items-center justify-center gap-2 rounded-lg border border-slate-200 bg-white px-3 py-2 text-xs font-semibold text-slate-700 transition hover:border-accent-300 hover:bg-accent-50 hover:text-accent-700"
              >
                Open AI chat
                <ArrowRight className="h-3.5 w-3.5 transition-transform group-hover:translate-x-0.5" />
              </Link>
            </div>

            <div className="rounded-2xl border border-slate-200 bg-white p-5 shadow-card">
              <div className="flex items-center justify-between">
                <h2 className="text-sm font-semibold text-ink">Knowledge base</h2>
                <button
                  type="button"
                  onClick={loadDocuments}
                  disabled={loading}
                  className="rounded-lg p-1.5 text-slate-400 transition hover:bg-slate-100 hover:text-accent-600 disabled:opacity-50"
                  aria-label="Refresh dashboard data"
                >
                  <RefreshCw className={`h-3.5 w-3.5 ${loading ? "animate-spin" : ""}`} />
                </button>
              </div>
              <dl className="mt-3 space-y-2.5 text-xs">
                <div className="flex items-center justify-between gap-3">
                  <dt className="text-slate-500">Documents</dt>
                  <dd className="font-semibold text-slate-700">
                    {showNumbers ? documents.length : "—"}
                  </dd>
                </div>
                <div className="flex items-center justify-between gap-3">
                  <dt className="text-slate-500">Indexed pages</dt>
                  <dd className="font-semibold text-slate-700">
                    {showNumbers ? totalPages : "—"}
                  </dd>
                </div>
                <div className="flex items-center justify-between gap-3">
                  <dt className="text-slate-500">Searchable chunks</dt>
                  <dd className="font-semibold text-slate-700">
                    {showNumbers ? totalChunks : "—"}
                  </dd>
                </div>
              </dl>
              {error && (
                <p className="mt-3 rounded-lg bg-red-50 px-2.5 py-2 text-[11px] text-red-700">
                  Data is unavailable. Retry from the document section.
                </p>
              )}
            </div>
          </aside>
        </div>
      </div>
    </>
  );
}
