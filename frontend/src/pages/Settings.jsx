import { useCallback, useEffect, useState } from "react";
import {
  CheckCircle2,
  FileCheck2,
  GitCompareArrows,
  Loader2,
  PlugZap,
  Quote,
  RefreshCw,
  ShieldCheck,
  XCircle,
} from "lucide-react";
import { useOutletContext } from "react-router-dom";

import Header from "../components/Header.jsx";
import { API_BASE_URL, checkHealth } from "../services/api.js";

const ANSWER_RULES = [
  {
    icon: FileCheck2,
    title: "Documents only",
    text: "The assistant uses only passages from the HR PDFs available to your account. It does not use general knowledge.",
  },
  {
    icon: Quote,
    title: "Server-built citations",
    text: "Filenames and page numbers come from the stored document data, not from the language model.",
  },
  {
    icon: GitCompareArrows,
    title: "Conflicts are shown",
    text: "When two documents give different values, both values and both sources are shown.",
  },
  {
    icon: ShieldCheck,
    title: "Safe fallback",
    text: "When the documents do not contain the answer, the assistant says so instead of guessing.",
  },
];

export default function Settings() {
  const { openSidebar } = useOutletContext();
  const [connection, setConnection] = useState("checking");
  const [lastChecked, setLastChecked] = useState(null);

  const testConnection = useCallback(async () => {
    setConnection("checking");
    try {
      await checkHealth();
      setConnection("online");
    } catch {
      setConnection("offline");
    } finally {
      setLastChecked(new Date());
    }
  }, []);

  useEffect(() => {
    testConnection();
  }, [testConnection]);

  const statusView = {
    checking: {
      label: "Checking…",
      icon: Loader2,
      iconClass: "text-slate-400 animate-spin",
      badge: "bg-slate-100 text-slate-600",
    },
    online: {
      label: "Connected",
      icon: CheckCircle2,
      iconClass: "text-emerald-600",
      badge: "bg-emerald-50 text-emerald-700 ring-emerald-600/10",
    },
    offline: {
      label: "Offline",
      icon: XCircle,
      iconClass: "text-red-600",
      badge: "bg-red-50 text-red-700 ring-red-600/10",
    },
  }[connection];
  const StatusIcon = statusView.icon;

  return (
    <>
      <Header
        title="Settings"
        description="Active connection and answer behaviour for this workspace."
        onMenu={openSidebar}
      />

      <div className="mx-auto max-w-4xl space-y-6 px-4 py-6 sm:px-6 lg:px-8">
        <section className="card-glow rounded-2xl border border-slate-200 bg-white p-5 shadow-card sm:p-6">
          <div className="flex flex-col gap-4 sm:flex-row sm:items-start sm:justify-between">
            <div>
              <div className="flex items-center gap-2">
                <span className="flex h-7 w-7 items-center justify-center rounded-lg bg-gradient-to-br from-accent-600 to-violet2 text-white shadow-md shadow-accent-600/25">
                  <PlugZap className="h-3.5 w-3.5" />
                </span>
                <h2 className="text-sm font-semibold text-ink">Backend connection</h2>
              </div>
              <p className="mt-1 text-sm text-slate-500">
                The frontend uses this API address for sign-in, documents and chat.
              </p>
            </div>
            <span
              className={`inline-flex w-fit items-center gap-1.5 rounded-full px-2.5 py-1 text-[11px] font-semibold ring-1 ring-inset ${statusView.badge}`}
            >
              <StatusIcon className={`h-3.5 w-3.5 ${statusView.iconClass}`} />
              {statusView.label}
            </span>
          </div>

          <dl className="mt-5 grid grid-cols-1 gap-4 sm:grid-cols-2">
            <div className="rounded-xl border border-slate-200 bg-slate-50/70 px-3.5 py-3">
              <dt className="text-[11px] font-medium uppercase tracking-wide text-slate-400">
                API base URL
              </dt>
              <dd className="mt-1 break-all font-mono text-xs text-slate-700">
                {API_BASE_URL}
              </dd>
            </div>
            <div className="rounded-xl border border-slate-200 bg-slate-50/70 px-3.5 py-3">
              <dt className="text-[11px] font-medium uppercase tracking-wide text-slate-400">
                Last checked
              </dt>
              <dd className="mt-1 text-xs text-slate-700">
                {lastChecked
                  ? lastChecked.toLocaleTimeString([], {
                      hour: "2-digit",
                      minute: "2-digit",
                      second: "2-digit",
                    })
                  : "Not checked yet"}
              </dd>
            </div>
          </dl>

          <button
            type="button"
            onClick={testConnection}
            disabled={connection === "checking"}
            className="mt-4 inline-flex items-center gap-2 rounded-lg border border-slate-200 bg-white px-3.5 py-2 text-xs font-semibold text-slate-700 transition hover:border-accent-300 hover:bg-accent-50 hover:text-accent-700 disabled:opacity-60"
          >
            <RefreshCw
              className={`h-3.5 w-3.5 ${connection === "checking" ? "animate-spin" : ""}`}
            />
            Test connection
          </button>

          {connection === "offline" && (
            <p className="mt-3 rounded-lg border border-red-200 bg-red-50 px-3 py-2 text-xs leading-relaxed text-red-700">
              The backend is not reachable. Start it with{" "}
              <code className="rounded bg-white px-1 py-0.5 font-mono text-[11px]">
                uvicorn app.main:app --reload
              </code>{" "}
              in the backend folder.
            </p>
          )}
        </section>

        <section className="rounded-2xl border border-slate-200 bg-white p-5 shadow-card sm:p-6">
          <h2 className="text-sm font-semibold text-ink">Answer behaviour</h2>
          <p className="mt-1 text-sm text-slate-500">
            These rules are enforced by the backend for every question.
          </p>
          <div className="mt-4 grid grid-cols-1 gap-3 sm:grid-cols-2">
            {ANSWER_RULES.map(({ icon: Icon, title, text }) => (
              <div
                key={title}
                className="group rounded-xl border border-slate-200 bg-slate-50/50 p-4 transition hover:-translate-y-0.5 hover:border-accent-300 hover:bg-accent-50/40"
              >
                <span className="flex h-8 w-8 items-center justify-center rounded-lg bg-gradient-to-br from-accent-600 to-violet2 text-white shadow-md shadow-accent-600/20 transition-transform duration-300 group-hover:scale-105">
                  <Icon className="h-4 w-4" />
                </span>
                <h3 className="mt-2 text-xs font-semibold text-slate-700">{title}</h3>
                <p className="mt-1 text-[11px] leading-relaxed text-slate-500">{text}</p>
              </div>
            ))}
          </div>
        </section>

        <p className="px-1 text-[11px] leading-relaxed text-slate-400">
          This page is read-only. The backend has no endpoint for changing model or
          retrieval settings, so no settings are saved here.
        </p>
      </div>
    </>
  );
}
