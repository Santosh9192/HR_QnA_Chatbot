import { useCallback, useEffect, useMemo, useState } from "react";
import { useOutletContext } from "react-router-dom";
import {
  CheckCircle2,
  KeyRound,
  Loader2,
  RefreshCw,
  Search,
  UserCheck,
  UserX,
  X,
} from "lucide-react";

import ConfirmDialog from "../../components/ConfirmDialog.jsx";
import Header from "../../components/Header.jsx";
import { useToast } from "../../components/Toast.jsx";
import { getEmployees, updateEmployee } from "../../services/api.js";
import { formatDate } from "../../utils/format.js";

const APPROVAL_STYLES = {
  approved: "bg-emerald-50 text-emerald-700 ring-emerald-600/10",
  pending: "bg-amber-50 text-amber-700 ring-amber-600/10",
  rejected: "bg-red-50 text-red-700 ring-red-600/10",
};

function ResetPasswordDialog({ target, onClose, onSaved }) {
  const { notify } = useToast();
  const [password, setPassword] = useState("");
  const [confirmPassword, setConfirmPassword] = useState("");
  const [error, setError] = useState("");
  const [saving, setSaving] = useState(false);

  useEffect(() => {
    setPassword("");
    setConfirmPassword("");
    setError("");
    setSaving(false);
  }, [target?.id]);

  if (!target) return null;

  const onSubmit = async (event) => {
    event.preventDefault();
    if (password.length < 8) {
      setError("Password must be at least 8 characters.");
      return;
    }
    if (password !== confirmPassword) {
      setError("The passwords do not match.");
      return;
    }

    setSaving(true);
    setError("");
    try {
      const updated = await updateEmployee(target.id, { password });
      notify(`Password reset for ${target.email}.`, "success");
      onSaved?.(updated);
      onClose();
    } catch (resetError) {
      setError(resetError.message || "Could not reset the password.");
    } finally {
      setSaving(false);
    }
  };

  return (
    <div
      className="fixed inset-0 z-[55] flex items-center justify-center bg-black/55 p-4 backdrop-blur-sm"
      role="dialog"
      aria-modal="true"
      aria-labelledby="reset-password-title"
      onMouseDown={(event) => {
        if (event.target === event.currentTarget && !saving) onClose();
      }}
    >
      <div className="relative w-full max-w-md rounded-2xl border border-slate-200 bg-white p-5 shadow-2xl">
        <button
          type="button"
          onClick={onClose}
          disabled={saving}
          className="absolute right-3 top-3 rounded-lg p-1.5 text-slate-400 transition hover:bg-slate-100 hover:text-slate-600"
          aria-label="Close dialog"
        >
          <X className="h-4 w-4" />
        </button>

        <div className="flex items-start gap-3">
          <span className="flex h-10 w-10 shrink-0 items-center justify-center rounded-full bg-indigo-50 text-indigo-700">
            <KeyRound className="h-5 w-5" />
          </span>
          <div className="min-w-0">
            <h2 id="reset-password-title" className="text-base font-semibold text-slate-900">
              Reset employee password
            </h2>
            <p className="mt-1 truncate text-sm text-slate-500">{target.email}</p>
          </div>
        </div>

        <form onSubmit={onSubmit} className="mt-5 space-y-4" noValidate>
          {error && (
            <div
              role="alert"
              className="rounded-lg border border-red-200 bg-red-50 px-3 py-2.5 text-sm text-red-700"
            >
              {error}
            </div>
          )}

          <div>
            <label
              htmlFor="reset-password"
              className="mb-1.5 block text-sm font-medium text-slate-700"
            >
              New password
            </label>
            <input
              id="reset-password"
              type="password"
              autoComplete="new-password"
              value={password}
              onChange={(event) => setPassword(event.target.value)}
              placeholder="At least 8 characters"
              className="w-full rounded-lg border border-slate-300 px-3 py-2.5 text-sm outline-none transition focus:border-indigo-500 focus:ring-2 focus:ring-indigo-100"
              disabled={saving}
            />
          </div>

          <div>
            <label
              htmlFor="reset-confirm"
              className="mb-1.5 block text-sm font-medium text-slate-700"
            >
              Confirm new password
            </label>
            <input
              id="reset-confirm"
              type="password"
              autoComplete="new-password"
              value={confirmPassword}
              onChange={(event) => setConfirmPassword(event.target.value)}
              placeholder="Enter the password again"
              className="w-full rounded-lg border border-slate-300 px-3 py-2.5 text-sm outline-none transition focus:border-indigo-500 focus:ring-2 focus:ring-indigo-100"
              disabled={saving}
            />
          </div>

          <div className="flex justify-end gap-2 pt-1">
            <button
              type="button"
              onClick={onClose}
              disabled={saving}
              className="rounded-lg border border-slate-200 bg-white px-3.5 py-2 text-sm font-semibold text-slate-700 transition hover:bg-slate-100 disabled:opacity-50"
            >
              Cancel
            </button>
            <button
              type="submit"
              disabled={saving}
              className="inline-flex items-center gap-2 rounded-lg bg-indigo-700 px-3.5 py-2 text-sm font-semibold text-white transition hover:bg-indigo-800 disabled:cursor-not-allowed disabled:opacity-60"
            >
              {saving && <Loader2 className="h-4 w-4 animate-spin" />}
              Reset password
            </button>
          </div>
        </form>
      </div>
    </div>
  );
}

export default function AdminEmployees() {
  const { openSidebar } = useOutletContext();
  const { notify } = useToast();
  const [employees, setEmployees] = useState([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [search, setSearch] = useState("");
  const [busyId, setBusyId] = useState(null);
  const [deactivateTarget, setDeactivateTarget] = useState(null);
  const [resetTarget, setResetTarget] = useState(null);

  const loadEmployees = useCallback(async ({ silent = false } = {}) => {
    if (!silent) setLoading(true);
    setError("");
    try {
      const data = await getEmployees();
      setEmployees(data.users || []);
    } catch (loadError) {
      setError(loadError.message || "Could not load employees.");
    } finally {
      if (!silent) setLoading(false);
    }
  }, []);

  useEffect(() => {
    loadEmployees();
  }, [loadEmployees]);

  const filtered = useMemo(() => {
    const query = search.trim().toLowerCase();
    if (!query) return employees;
    return employees.filter((employee) =>
      `${employee.name || ""} ${employee.email || ""}`.toLowerCase().includes(query)
    );
  }, [employees, search]);

  const activeCount = employees.filter(
    (employee) => employee.is_active && employee.approval_status === "approved"
  ).length;
  const pendingCount = employees.filter(
    (employee) => employee.approval_status === "pending"
  ).length;

  const setActive = async (employee, isActive) => {
    setBusyId(employee.id);
    try {
      const updated = await updateEmployee(employee.id, { is_active: isActive });
      setEmployees((current) =>
        current.map((item) => (item.id === employee.id ? updated : item))
      );
      notify(
        `${employee.name || employee.email} ${
          isActive ? "activated" : "deactivated"
        }.`,
        "success"
      );
    } catch (actionError) {
      notify(actionError.message || "Could not update the employee.", "error");
      if (actionError.status === 404) await loadEmployees({ silent: true });
    } finally {
      setBusyId(null);
    }
  };

  const handleDeactivateConfirmed = async () => {
    if (!deactivateTarget) return;
    const target = deactivateTarget;
    await setActive(target, false);
    setDeactivateTarget(null);
  };

  const handleUpdated = (updated) => {
    setEmployees((current) =>
      current.map((item) => (item.id === updated.id ? updated : item))
    );
  };

  return (
    <>
      <Header
        title="Employees"
        description="Review employee accounts, control sign-in access, and reset passwords."
        onMenu={openSidebar}
        actions={
          <button
            type="button"
            onClick={() => loadEmployees()}
            disabled={loading}
            className="inline-flex items-center gap-2 rounded-lg border border-slate-200 bg-white px-3.5 py-2 text-sm font-semibold text-slate-700 shadow-sm transition hover:border-indigo-300 hover:bg-indigo-50 hover:text-indigo-700 disabled:opacity-60"
          >
            <RefreshCw className={`h-4 w-4 ${loading ? "animate-spin" : ""}`} />
            Refresh
          </button>
        }
      />

      <div className="space-y-5 px-4 py-6 sm:px-6 lg:px-8">
        <div className="grid grid-cols-1 gap-4 sm:grid-cols-3">
          <div className="rounded-xl border border-slate-200 bg-white p-4 shadow-card">
            <p className="text-xs font-medium text-slate-500">Total employees</p>
            <p className="mt-1 text-2xl font-semibold text-slate-900">
              {loading ? "—" : employees.length}
            </p>
          </div>
          <div className="rounded-xl border border-slate-200 bg-white p-4 shadow-card">
            <p className="text-xs font-medium text-slate-500">Active approved</p>
            <p className="mt-1 text-2xl font-semibold text-emerald-600">
              {loading ? "—" : activeCount}
            </p>
          </div>
          <div className="rounded-xl border border-slate-200 bg-white p-4 shadow-card">
            <p className="text-xs font-medium text-slate-500">Pending approval</p>
            <p className="mt-1 text-2xl font-semibold text-amber-600">
              {loading ? "—" : pendingCount}
            </p>
          </div>
        </div>

        <section className="rounded-xl border border-slate-200 bg-white shadow-card">
          <div className="flex flex-col gap-3 border-b border-slate-100 p-4 sm:flex-row sm:items-center sm:justify-between sm:px-5">
            <div className="flex items-center gap-2">
              <UserCheck className="h-4 w-4 text-indigo-600" />
              <h2 className="text-sm font-semibold text-slate-800">
                Employee accounts
              </h2>
            </div>
            <div className="relative w-full sm:w-72">
              <Search className="pointer-events-none absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-slate-400" />
              <input
                type="search"
                value={search}
                onChange={(event) => setSearch(event.target.value)}
                placeholder="Search name or email"
                aria-label="Search employees"
                className="w-full rounded-lg border border-slate-200 bg-slate-50 py-2 pl-9 pr-3 text-sm outline-none transition focus:border-indigo-400 focus:bg-white focus:ring-2 focus:ring-indigo-100"
              />
            </div>
          </div>

          {loading ? (
            <div className="space-y-3 p-5">
              {[0, 1, 2, 3].map((item) => (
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
                  Could not load employees.
                </p>
                <p className="mt-1 text-sm text-red-700">{error}</p>
                <button
                  type="button"
                  onClick={() => loadEmployees()}
                  className="mt-3 inline-flex items-center gap-1.5 rounded-lg border border-red-200 bg-white px-3 py-1.5 text-xs font-semibold text-red-700 hover:bg-red-50"
                >
                  <RefreshCw className="h-3.5 w-3.5" />
                  Try again
                </button>
              </div>
            </div>
          ) : filtered.length === 0 ? (
            <div className="flex flex-col items-center px-6 py-12 text-center">
              <span className="flex h-12 w-12 items-center justify-center rounded-full bg-slate-100 text-slate-400">
                <UserCheck className="h-6 w-6" />
              </span>
              <h3 className="mt-3 text-sm font-semibold text-slate-700">
                {employees.length === 0 ? "No employee accounts yet" : "No matching employees"}
              </h3>
              <p className="mt-1 max-w-sm text-sm text-slate-500">
                {employees.length === 0
                  ? "Approved and pending employees will appear here."
                  : "Try a different name or email."}
              </p>
            </div>
          ) : (
            <div className="overflow-x-auto">
              <table className="w-full min-w-[760px] text-left text-sm">
                <thead>
                  <tr className="border-b border-slate-200 text-[11px] font-semibold uppercase tracking-wide text-slate-400">
                    <th className="px-4 py-3">Employee</th>
                    <th className="px-4 py-3">Approval</th>
                    <th className="px-4 py-3">Access</th>
                    <th className="px-4 py-3">Created</th>
                    <th className="px-4 py-3 text-right">Actions</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-100">
                  {filtered.map((employee) => {
                    const busy = busyId === employee.id;
                    const approvalStyle =
                      APPROVAL_STYLES[employee.approval_status] ||
                      "bg-slate-100 text-slate-600 ring-slate-500/10";
                    const isApproved = employee.approval_status === "approved";
                    return (
                      <tr key={employee.id} className="hover:bg-slate-50/70">
                        <td className="px-4 py-3">
                          <p className="font-medium text-slate-800">
                            {employee.name || "—"}
                          </p>
                          <p className="text-xs text-slate-500">{employee.email}</p>
                        </td>
                        <td className="px-4 py-3">
                          <span
                            className={`inline-flex rounded-full px-2 py-0.5 text-[10px] font-semibold capitalize ring-1 ring-inset ${approvalStyle}`}
                          >
                            {employee.approval_status}
                          </span>
                        </td>
                        <td className="px-4 py-3">
                          {employee.is_active ? (
                            <span className="inline-flex items-center gap-1 text-xs font-medium text-emerald-700">
                              <CheckCircle2 className="h-3.5 w-3.5" />
                              Active
                            </span>
                          ) : (
                            <span className="inline-flex items-center gap-1 text-xs font-medium text-slate-500">
                              <UserX className="h-3.5 w-3.5" />
                              Inactive
                            </span>
                          )}
                        </td>
                        <td className="px-4 py-3 text-slate-500">
                          {formatDate(employee.created_at)}
                        </td>
                        <td className="px-4 py-3">
                          <div className="flex justify-end gap-2">
                            {isApproved && (
                              <>
                                <button
                                  type="button"
                                  onClick={() => setResetTarget(employee)}
                                  disabled={busy}
                                  className="inline-flex items-center gap-1.5 rounded-lg border border-slate-200 bg-white px-2.5 py-1.5 text-xs font-semibold text-slate-600 transition hover:border-indigo-300 hover:bg-indigo-50 hover:text-indigo-700 disabled:opacity-50"
                                >
                                  <KeyRound className="h-3.5 w-3.5" />
                                  Reset password
                                </button>
                                {employee.is_active ? (
                                  <button
                                    type="button"
                                    onClick={() => setDeactivateTarget(employee)}
                                    disabled={busy}
                                    className="inline-flex items-center gap-1.5 rounded-lg border border-slate-200 bg-white px-2.5 py-1.5 text-xs font-semibold text-slate-600 transition hover:border-red-200 hover:bg-red-50 hover:text-red-700 disabled:opacity-50"
                                  >
                                    {busy ? (
                                      <Loader2 className="h-3.5 w-3.5 animate-spin" />
                                    ) : (
                                      <UserX className="h-3.5 w-3.5" />
                                    )}
                                    Deactivate
                                  </button>
                                ) : (
                                  <button
                                    type="button"
                                    onClick={() => setActive(employee, true)}
                                    disabled={busy}
                                    className="inline-flex items-center gap-1.5 rounded-lg bg-indigo-700 px-2.5 py-1.5 text-xs font-semibold text-white transition hover:bg-indigo-800 disabled:opacity-50"
                                  >
                                    {busy ? (
                                      <Loader2 className="h-3.5 w-3.5 animate-spin" />
                                    ) : (
                                      <UserCheck className="h-3.5 w-3.5" />
                                    )}
                                    Activate
                                  </button>
                                )}
                              </>
                            )}
                            {!isApproved && (
                              <span className="text-xs text-slate-400">
                                Manage from Pending approvals
                              </span>
                            )}
                          </div>
                        </td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>
          )}
        </section>
      </div>

      <ConfirmDialog
        open={Boolean(deactivateTarget)}
        title="Deactivate this employee?"
        description={
          deactivateTarget
            ? `${deactivateTarget.name || deactivateTarget.email} will not be able to sign in or use existing sessions. You can activate the account again later.`
            : ""
        }
        confirmLabel="Deactivate employee"
        busy={busyId === deactivateTarget?.id}
        onConfirm={handleDeactivateConfirmed}
        onCancel={() => {
          if (!busyId) setDeactivateTarget(null);
        }}
      />

      <ResetPasswordDialog
        target={resetTarget}
        onClose={() => setResetTarget(null)}
        onSaved={handleUpdated}
      />
    </>
  );
}
