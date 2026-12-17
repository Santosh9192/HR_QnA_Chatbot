import { useCallback, useEffect, useState } from "react";
import { Link, useOutletContext } from "react-router-dom";
import {
  ArrowRight,
  Clock,
  FileText,
  Files,
  Layers,
  RefreshCw,
  Upload,
  UserCheck,
  Users,
} from "lucide-react";

import ConfirmDialog from "../../components/ConfirmDialog.jsx";
import Header from "../../components/Header.jsx";
import PendingRegistrationsTable from "../../components/PendingRegistrationsTable.jsx";
import { useToast } from "../../components/Toast.jsx";
import {
  approveRegistration,
  getDocuments,
  getEmployees,
  getPendingRegistrations,
  rejectRegistration,
} from "../../services/api.js";
import { formatDate } from "../../utils/format.js";

function StatCard({ label, value, detail, icon: Icon, to, tone = "indigo" }) {
  const tones = {
    indigo: "bg-indigo-50 text-indigo-700",
    amber: "bg-amber-50 text-amber-700",
    emerald: "bg-emerald-50 text-emerald-700",
    slate: "bg-slate-100 text-slate-600",
  };

  const content = (
    <div className="rounded-xl border border-slate-200 bg-white p-4 shadow-card transition hover:border-indigo-300 hover:shadow-lift sm:p-5">
      <div className="flex items-center justify-between gap-2">
        <p className="text-xs font-medium text-slate-500">{label}</p>
        <span
          className={`flex h-9 w-9 items-center justify-center rounded-lg ${
            tones[tone] || tones.indigo
          }`}
        >
          <Icon className="h-4 w-4" />
        </span>
      </div>
      <p className="mt-3 text-3xl font-semibold tracking-tight text-slate-900">
        {value}
      </p>
      <p className="mt-0.5 text-[11px] text-slate-400">{detail}</p>
    </div>
  );

  return to ? (
    <Link to={to} className="block">
      {content}
    </Link>
  ) : (
    content
  );
}

const STATUS_STYLES = {
  completed: "bg-emerald-50 text-emerald-700 ring-emerald-600/10",
  no_text: "bg-amber-50 text-amber-700 ring-amber-600/10",
  failed: "bg-red-50 text-red-700 ring-red-600/10",
};

export default function AdminDashboard() {
  const { openSidebar } = useOutletContext();
  const { notify } = useToast();
  const [registrations, setRegistrations] = useState([]);
  const [employees, setEmployees] = useState([]);
  const [documents, setDocuments] = useState([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [busyId, setBusyId] = useState(null);
  const [rejectTarget, setRejectTarget] = useState(null);

  const loadOverview = useCallback(async ({ silent = false } = {}) => {
    if (!silent) setLoading(true);
    setError("");
    try {
      const [registrationData, employeeData, documentData] = await Promise.all([
        getPendingRegistrations(),
        getEmployees(),
        getDocuments(),
      ]);
      setRegistrations(registrationData.registrations || []);
      setEmployees(employeeData.users || []);
      setDocuments(documentData.documents || []);
    } catch (loadError) {
      setError(loadError.message || "Could not load the admin dashboard.");
    } finally {
      if (!silent) setLoading(false);
    }
  }, []);

  useEffect(() => {
    loadOverview();
  }, [loadOverview]);

  const activeEmployees = employees.filter(
    (employee) => employee.is_active && employee.approval_status === "approved"
  ).length;
  const totalChunks = documents.reduce(
    (total, document) => total + (document.total_chunks || 0),
    0
  );
  const recentDocuments = documents.slice(0, 4);
  const pendingPreview = registrations.slice(0, 5);
  const showNumbers = !loading && !error;

  const handleApprove = async (registration) => {
    setBusyId(registration.id);
    try {
      await approveRegistration(registration.id);
      notify(`${registration.name || registration.email} approved.`, "success");
      await loadOverview({ silent: true });
    } catch (actionError) {
      notify(actionError.message || "Could not approve the registration.", "error");
      await loadOverview({ silent: true });
    } finally {
      setBusyId(null);
    }
  };

  const handleRejectConfirmed = async () => {
    if (!rejectTarget) return;
    const target = rejectTarget;
    setBusyId(target.id);
    try {
      await rejectRegistration(target.id);
      setRejectTarget(null);
      notify(`${target.name || target.email} rejected.`, "success");
      await loadOverview({ silent: true });
    } catch (actionError) {
      notify(actionError.message || "Could not reject the registration.", "error");
      setRejectTarget(null);
      await loadOverview({ silent: true });
    } finally {
      setBusyId(null);
    }
  };

  return (
    <>
      <Header
        title="Admin dashboard"
        description="Review registrations, manage employees, and keep the document library current."
        onMenu={openSidebar}
        actions={
          <>
            <button
              type="button"
              onClick={() => loadOverview()}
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
              <Upload className="h-4 w-4" />
              Upload document
            </Link>
          </>
        }
      />

      <div className="space-y-6 px-4 py-6 sm:px-6 lg:px-8">
        <section className="rounded-2xl bg-indigo-800 px-6 py-6 text-white shadow-[0_20px_45px_-30px_rgba(49,46,129,0.8)] sm:px-8">
          <div className="flex flex-col gap-4 lg:flex-row lg:items-center lg:justify-between">
            <div className="max-w-2xl">
              <p className="text-xs font-semibold uppercase tracking-[0.14em] text-indigo-200">
                Admin workspace
              </p>
              <h2 className="mt-1.5 text-2xl font-semibold tracking-tight">
                Manage your HR policy assistant
              </h2>
              <p className="mt-1.5 text-sm leading-relaxed text-indigo-100/85">
                Approve employees and keep the HR PDF library current. Every
                uploaded document is available to all employees right away.
              </p>
            </div>
            <div className="flex flex-wrap gap-2">
              <Link
                to="/admin/registrations"
                className="inline-flex items-center gap-2 rounded-lg bg-white px-4 py-2.5 text-sm font-semibold text-indigo-800 transition hover:bg-indigo-50"
              >
                Pending approvals
                {showNumbers && registrations.length > 0 && (
                  <span className="rounded-full bg-amber-100 px-2 py-0.5 text-[11px] font-semibold text-amber-800">
                    {registrations.length}
                  </span>
                )}
              </Link>
              <Link
                to="/admin/employees"
                className="inline-flex items-center gap-2 rounded-lg border border-white/25 bg-white/10 px-4 py-2.5 text-sm font-semibold text-white transition hover:bg-white/20"
              >
                Manage employees
              </Link>
            </div>
          </div>
        </section>

        {error && (
          <div className="rounded-xl border border-red-200 bg-red-50 p-4">
            <p className="text-sm font-medium text-red-800">
              The admin dashboard could not load.
            </p>
            <p className="mt-1 text-sm text-red-700">{error}</p>
            <button
              type="button"
              onClick={() => loadOverview()}
              className="mt-3 inline-flex items-center gap-1.5 rounded-lg border border-red-200 bg-white px-3 py-1.5 text-xs font-semibold text-red-700 hover:bg-red-50"
            >
              <RefreshCw className="h-3.5 w-3.5" />
              Try again
            </button>
          </div>
        )}

        <section className="grid grid-cols-1 gap-4 sm:grid-cols-2 xl:grid-cols-5">
          <StatCard
            label="Pending approvals"
            value={showNumbers ? registrations.length : "—"}
            detail="Employee registrations to review"
            icon={Clock}
            tone="amber"
            to="/admin/registrations"
          />
          <StatCard
            label="Employees"
            value={showNumbers ? employees.length : "—"}
            detail="Total employee accounts"
            icon={Users}
            tone="indigo"
            to="/admin/employees"
          />
          <StatCard
            label="Active approved"
            value={showNumbers ? activeEmployees : "—"}
            detail="Employees who can sign in"
            icon={UserCheck}
            tone="emerald"
            to="/admin/employees"
          />
          <StatCard
            label="Documents"
            value={showNumbers ? documents.length : "—"}
            detail="HR PDFs in the library"
            icon={Files}
            tone="indigo"
            to="/documents"
          />
          <StatCard
            label="Searchable chunks"
            value={showNumbers ? totalChunks.toLocaleString() : "—"}
            detail="Indexed passages for retrieval"
            icon={Layers}
            tone="slate"
          />
        </section>

        <div className="grid grid-cols-1 gap-6 xl:grid-cols-3">
          <section className="rounded-xl border border-slate-200 bg-white shadow-card xl:col-span-2">
            <div className="flex items-center justify-between gap-3 border-b border-slate-100 px-4 py-3.5 sm:px-5">
              <div>
                <h2 className="text-sm font-semibold text-slate-800">
                  Pending employee registrations
                </h2>
                <p className="text-xs text-slate-500">
                  Approve or reject new accounts.
                </p>
              </div>
              <Link
                to="/admin/registrations"
                className="inline-flex shrink-0 items-center gap-1 text-xs font-semibold text-indigo-700 hover:text-indigo-600"
              >
                View all
                <ArrowRight className="h-3.5 w-3.5" />
              </Link>
            </div>

            {loading ? (
              <div className="space-y-3 p-5">
                {[0, 1, 2].map((item) => (
                  <div key={item} className="h-14 animate-pulse rounded-lg bg-slate-100" />
                ))}
              </div>
            ) : error ? (
              <p className="p-5 text-sm text-slate-500">
                Pending registrations are unavailable.
              </p>
            ) : pendingPreview.length === 0 ? (
              <div className="flex flex-col items-center px-6 py-10 text-center">
                <span className="flex h-11 w-11 items-center justify-center rounded-full bg-slate-100 text-slate-400">
                  <UserCheck className="h-5 w-5" />
                </span>
                <p className="mt-3 text-sm font-semibold text-slate-700">
                  No pending registrations
                </p>
                <p className="mt-1 text-xs text-slate-500">
                  New registrations will appear here.
                </p>
              </div>
            ) : (
              <>
                <PendingRegistrationsTable
                  registrations={pendingPreview}
                  busyId={busyId}
                  onApprove={handleApprove}
                  onReject={(registration) => setRejectTarget(registration)}
                />
                {registrations.length > pendingPreview.length && (
                  <p className="border-t border-slate-100 px-4 py-3 text-xs text-slate-500 sm:px-5">
                    Showing {pendingPreview.length} of {registrations.length} pending
                    registrations.{" "}
                    <Link
                      to="/admin/registrations"
                      className="font-semibold text-indigo-700 hover:text-indigo-600"
                    >
                      Review all
                    </Link>
                  </p>
                )}
              </>
            )}
          </section>

          <section className="rounded-xl border border-slate-200 bg-white shadow-card">
            <div className="flex items-center justify-between gap-3 border-b border-slate-100 px-4 py-3.5 sm:px-5">
              <div>
                <h2 className="text-sm font-semibold text-slate-800">
                  Recent documents
                </h2>
                <p className="text-xs text-slate-500">Newest uploads first.</p>
              </div>
              <Link
                to="/documents"
                className="inline-flex shrink-0 items-center gap-1 text-xs font-semibold text-indigo-700 hover:text-indigo-600"
              >
                Manage
                <ArrowRight className="h-3.5 w-3.5" />
              </Link>
            </div>

            {loading ? (
              <div className="space-y-3 p-4">
                {[0, 1, 2].map((item) => (
                  <div key={item} className="h-12 animate-pulse rounded-lg bg-slate-100" />
                ))}
              </div>
            ) : error ? (
              <p className="p-4 text-sm text-slate-500">
                Recent documents are unavailable.
              </p>
            ) : recentDocuments.length === 0 ? (
              <div className="flex flex-col items-center px-5 py-9 text-center">
                <FileText className="h-6 w-6 text-slate-400" />
                <p className="mt-2 text-sm font-semibold text-slate-700">
                  No documents yet
                </p>
                <Link
                  to="/documents"
                  className="mt-3 inline-flex items-center gap-1.5 rounded-lg bg-indigo-700 px-3 py-1.5 text-xs font-semibold text-white hover:bg-indigo-800"
                >
                  <Upload className="h-3.5 w-3.5" />
                  Upload a PDF
                </Link>
              </div>
            ) : (
              <ul className="divide-y divide-slate-100">
                {recentDocuments.map((document) => {
                  const statusStyle = STATUS_STYLES[document.status] || "";
                  return (
                    <li key={document.document_id} className="px-4 py-3 sm:px-5">
                      <div className="flex items-start gap-2.5">
                        <span className="mt-0.5 flex h-8 w-8 shrink-0 items-center justify-center rounded-lg bg-indigo-50 text-indigo-700">
                          <FileText className="h-4 w-4" />
                        </span>
                        <div className="min-w-0 flex-1">
                          <p
                            className="truncate text-sm font-medium text-slate-800"
                            title={document.filename}
                          >
                            {document.filename}
                          </p>
                          <p className="mt-0.5 text-[11px] text-slate-500">
                            {document.total_pages} pages · {document.total_chunks} chunks
                            {document.created_at
                              ? ` · ${formatDate(document.created_at)}`
                              : ""}
                          </p>
                        </div>
                        <span
                          className={`shrink-0 rounded-full px-2 py-0.5 text-[10px] font-semibold ring-1 ring-inset ${
                            statusStyle || "bg-slate-100 text-slate-600 ring-slate-500/10"
                          }`}
                        >
                          {document.status === "completed"
                            ? "Indexed"
                            : document.status || "Unknown"}
                        </span>
                      </div>
                    </li>
                  );
                })}
              </ul>
            )}
          </section>
        </div>
      </div>

      <ConfirmDialog
        open={Boolean(rejectTarget)}
        title="Reject this registration?"
        description={
          rejectTarget
            ? `${
                rejectTarget.name || rejectTarget.email
              } will not be able to sign in. This action changes the account status to rejected.`
            : ""
        }
        confirmLabel="Reject registration"
        busy={busyId === rejectTarget?.id}
        onConfirm={handleRejectConfirmed}
        onCancel={() => {
          if (!busyId) setRejectTarget(null);
        }}
      />
    </>
  );
}
