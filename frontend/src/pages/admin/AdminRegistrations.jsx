import { useCallback, useEffect, useState } from "react";
import { useOutletContext } from "react-router-dom";
import { RefreshCw, UserCheck } from "lucide-react";

import ConfirmDialog from "../../components/ConfirmDialog.jsx";
import Header from "../../components/Header.jsx";
import PendingRegistrationsTable from "../../components/PendingRegistrationsTable.jsx";
import { useToast } from "../../components/Toast.jsx";
import {
  approveRegistration,
  getPendingRegistrations,
  rejectRegistration,
} from "../../services/api.js";

export default function AdminRegistrations() {
  const { openSidebar } = useOutletContext();
  const { notify } = useToast();
  const [registrations, setRegistrations] = useState([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [busyId, setBusyId] = useState(null);
  const [rejectTarget, setRejectTarget] = useState(null);

  const loadRegistrations = useCallback(async ({ silent = false } = {}) => {
    if (!silent) setLoading(true);
    setError("");
    try {
      const data = await getPendingRegistrations();
      setRegistrations(data.registrations || []);
    } catch (loadError) {
      setError(loadError.message || "Could not load pending registrations.");
    } finally {
      if (!silent) setLoading(false);
    }
  }, []);

  useEffect(() => {
    loadRegistrations();
  }, [loadRegistrations]);

  const handleApprove = async (registration) => {
    setBusyId(registration.id);
    try {
      await approveRegistration(registration.id);
      setRegistrations((current) =>
        current.filter((item) => item.id !== registration.id)
      );
      notify(`${registration.name || registration.email} approved.`, "success");
    } catch (actionError) {
      notify(actionError.message || "Could not approve the registration.", "error");
      if (actionError.status === 404 || actionError.status === 409) {
        await loadRegistrations({ silent: true });
      }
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
      setRegistrations((current) =>
        current.filter((item) => item.id !== target.id)
      );
      setRejectTarget(null);
      notify(`${target.name || target.email} rejected.`, "success");
    } catch (actionError) {
      notify(actionError.message || "Could not reject the registration.", "error");
      setRejectTarget(null);
      if (actionError.status === 404 || actionError.status === 409) {
        await loadRegistrations({ silent: true });
      }
    } finally {
      setBusyId(null);
    }
  };

  return (
    <>
      <Header
        title="Pending approvals"
        description="Approve or reject new employee registrations."
        onMenu={openSidebar}
        actions={
          <button
            type="button"
            onClick={() => loadRegistrations()}
            disabled={loading}
            className="inline-flex items-center gap-2 rounded-lg border border-slate-200 bg-white px-3.5 py-2 text-sm font-semibold text-slate-700 shadow-sm transition hover:border-indigo-300 hover:bg-indigo-50 hover:text-indigo-700 disabled:opacity-60"
          >
            <RefreshCw className={`h-4 w-4 ${loading ? "animate-spin" : ""}`} />
            Refresh
          </button>
        }
      />

      <div className="space-y-6 px-4 py-6 sm:px-6 lg:px-8">
        <section className="rounded-xl border border-slate-200 bg-white shadow-card">
          <div className="flex items-center justify-between gap-3 border-b border-slate-100 px-4 py-3.5 sm:px-5">
            <div className="flex items-center gap-2">
              <UserCheck className="h-4 w-4 text-indigo-600" />
              <h2 className="text-sm font-semibold text-slate-800">
                Pending employee registrations
              </h2>
            </div>
            {!loading && !error && (
              <span className="rounded-full bg-amber-50 px-2.5 py-1 text-xs font-semibold text-amber-700 ring-1 ring-inset ring-amber-600/10">
                {registrations.length} pending
              </span>
            )}
          </div>

          {loading ? (
            <div className="space-y-3 p-5">
              {[0, 1, 2].map((item) => (
                <div
                  key={item}
                  className="h-14 animate-pulse rounded-lg bg-slate-100"
                />
              ))}
            </div>
          ) : error ? (
            <div className="p-5">
              <div className="rounded-lg border border-red-200 bg-red-50 p-4">
                <p className="text-sm font-medium text-red-800">
                  Could not load pending registrations.
                </p>
                <p className="mt-1 text-sm text-red-700">{error}</p>
                <button
                  type="button"
                  onClick={() => loadRegistrations()}
                  className="mt-3 inline-flex items-center gap-1.5 rounded-lg border border-red-200 bg-white px-3 py-1.5 text-xs font-semibold text-red-700 hover:bg-red-50"
                >
                  <RefreshCw className="h-3.5 w-3.5" />
                  Try again
                </button>
              </div>
            </div>
          ) : registrations.length === 0 ? (
            <div className="flex flex-col items-center px-6 py-12 text-center">
              <span className="flex h-12 w-12 items-center justify-center rounded-full bg-slate-100 text-slate-400">
                <UserCheck className="h-6 w-6" />
              </span>
              <h3 className="mt-3 text-sm font-semibold text-slate-700">
                No pending registrations
              </h3>
              <p className="mt-1 max-w-sm text-sm text-slate-500">
                New employee registrations will appear here for review.
              </p>
            </div>
          ) : (
            <PendingRegistrationsTable
              registrations={registrations}
              busyId={busyId}
              onApprove={handleApprove}
              onReject={(registration) => setRejectTarget(registration)}
            />
          )}
        </section>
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
