import { useCallback, useEffect, useState } from "react";
import {
  FolderOpen,
  Loader2,
  RefreshCw,
  UserMinus,
  UserPlus,
  X,
} from "lucide-react";

import {
  assignDocument,
  getDocumentAssignments,
  getEmployees,
  removeDocumentAssignment,
} from "../services/api.js";
import { formatDate } from "../utils/format.js";
import { useToast } from "./Toast.jsx";

export default function AssignmentManager({ document, onClose }) {
  const { notify } = useToast();
  const [assignments, setAssignments] = useState([]);
  const [employees, setEmployees] = useState([]);
  const [selectedUserId, setSelectedUserId] = useState("");
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");
  const [busyKey, setBusyKey] = useState("");

  const documentId = document?.document_id || "";

  const loadData = useCallback(async () => {
    if (!documentId) return;
    setLoading(true);
    setError("");
    try {
      const [assignmentData, employeeData] = await Promise.all([
        getDocumentAssignments(documentId),
        getEmployees(),
      ]);
      setAssignments(assignmentData.assignments || []);
      setEmployees(employeeData.users || []);
    } catch (loadError) {
      setError(loadError.message || "Could not load document assignments.");
    } finally {
      setLoading(false);
    }
  }, [documentId]);

  useEffect(() => {
    setSelectedUserId("");
    setAssignments([]);
    setEmployees([]);
    setError("");
    if (documentId) loadData();
  }, [documentId, loadData]);

  useEffect(() => {
    if (!document) return undefined;
    const onKeyDown = (event) => {
      if (event.key === "Escape" && !busyKey) onClose?.();
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [document, busyKey, onClose]);

  if (!document) return null;

  const assignedIds = new Set(assignments.map((item) => item.user_id));
  const eligible = employees.filter(
    (employee) =>
      employee.approval_status === "approved" &&
      employee.is_active &&
      !assignedIds.has(employee.id)
  );

  const handleAssign = async (event) => {
    event.preventDefault();
    if (!selectedUserId || busyKey) return;
    setBusyKey("add");
    try {
      const result = await assignDocument(documentId, selectedUserId);
      setAssignments((current) => [
        ...current,
        {
          user_id: result.user_id,
          email: result.email,
          name: result.name,
          assigned_at: result.assigned_at,
          assigned_by: result.assigned_by,
        },
      ]);
      setSelectedUserId("");
      notify(`Document assigned to ${result.name || result.email}.`, "success");
    } catch (assignError) {
      notify(assignError.message || "Could not assign the document.", "error");
      if (assignError.status === 400 || assignError.status === 404 || assignError.status === 409) {
        await loadData();
      }
    } finally {
      setBusyKey("");
    }
  };

  const handleRemove = async (assignment) => {
    const key = `remove-${assignment.user_id}`;
    if (busyKey) return;
    setBusyKey(key);
    try {
      await removeDocumentAssignment(documentId, assignment.user_id);
      setAssignments((current) =>
        current.filter((item) => item.user_id !== assignment.user_id)
      );
      notify(
        `Assignment removed for ${assignment.name || assignment.email}.`,
        "success"
      );
    } catch (removeError) {
      notify(removeError.message || "Could not remove the assignment.", "error");
      if (removeError.status === 404) await loadData();
    } finally {
      setBusyKey("");
    }
  };

  return (
    <div
      className="fixed inset-0 z-[55] flex items-center justify-center bg-black/55 p-4 backdrop-blur-sm"
      role="dialog"
      aria-modal="true"
      aria-labelledby="assignment-title"
      onMouseDown={(event) => {
        if (event.target === event.currentTarget && !busyKey) onClose?.();
      }}
    >
      <div className="relative flex max-h-[90dvh] w-full max-w-2xl flex-col overflow-hidden rounded-2xl border border-slate-200 bg-white shadow-2xl">
        <div className="flex items-start justify-between gap-3 border-b border-slate-100 px-5 py-4">
          <div className="min-w-0">
            <h2 id="assignment-title" className="text-base font-semibold text-slate-900">
              Document assignments
            </h2>
            <p className="mt-0.5 truncate text-sm text-slate-500" title={document.filename}>
              {document.filename}
            </p>
          </div>
          <button
            type="button"
            onClick={onClose}
            disabled={Boolean(busyKey)}
            className="rounded-lg p-1.5 text-slate-400 transition hover:bg-slate-100 hover:text-slate-600 disabled:opacity-50"
            aria-label="Close assignments"
          >
            <X className="h-4 w-4" />
          </button>
        </div>

        <div className="subtle-scrollbar flex-1 overflow-y-auto px-5 py-5">
          {loading ? (
            <div className="space-y-3">
              {[0, 1, 2].map((item) => (
                <div key={item} className="h-14 animate-pulse rounded-lg bg-slate-100" />
              ))}
            </div>
          ) : error ? (
            <div className="rounded-lg border border-red-200 bg-red-50 p-4">
              <p className="text-sm font-medium text-red-800">
                Could not load assignments.
              </p>
              <p className="mt-1 text-sm text-red-700">{error}</p>
              <button
                type="button"
                onClick={loadData}
                className="mt-3 inline-flex items-center gap-1.5 rounded-lg border border-red-200 bg-white px-3 py-1.5 text-xs font-semibold text-red-700 hover:bg-red-50"
              >
                <RefreshCw className="h-3.5 w-3.5" />
                Try again
              </button>
            </div>
          ) : (
            <>
              <form onSubmit={handleAssign} className="rounded-xl border border-slate-200 bg-slate-50 p-4">
                <label
                  htmlFor="assign-employee"
                  className="block text-sm font-semibold text-slate-800"
                >
                  Assign to an approved employee
                </label>
                <p className="mt-0.5 text-xs text-slate-500">
                  Only approved and active employee accounts can receive documents.
                </p>
                <div className="mt-3 flex flex-col gap-2 sm:flex-row">
                  <select
                    id="assign-employee"
                    value={selectedUserId}
                    onChange={(event) => setSelectedUserId(event.target.value)}
                    disabled={Boolean(busyKey) || eligible.length === 0}
                    className="min-w-0 flex-1 rounded-lg border border-slate-300 bg-white px-3 py-2.5 text-sm text-slate-800 outline-none transition focus:border-indigo-500 focus:ring-2 focus:ring-indigo-100 disabled:bg-slate-100 disabled:text-slate-400"
                  >
                    <option value="">
                      {eligible.length === 0
                        ? "No eligible employees left"
                        : "Select an employee"}
                    </option>
                    {eligible.map((employee) => (
                      <option key={employee.id} value={employee.id}>
                        {employee.name
                          ? `${employee.name} (${employee.email})`
                          : employee.email}
                      </option>
                    ))}
                  </select>
                  <button
                    type="submit"
                    disabled={!selectedUserId || Boolean(busyKey)}
                    className="inline-flex shrink-0 items-center justify-center gap-2 rounded-lg bg-indigo-700 px-4 py-2.5 text-sm font-semibold text-white transition hover:bg-indigo-800 disabled:cursor-not-allowed disabled:opacity-50"
                  >
                    {busyKey === "add" ? (
                      <Loader2 className="h-4 w-4 animate-spin" />
                    ) : (
                      <UserPlus className="h-4 w-4" />
                    )}
                    Assign
                  </button>
                </div>
              </form>

              <div className="mt-5">
                <div className="mb-2 flex items-center justify-between gap-2">
                  <h3 className="text-sm font-semibold text-slate-800">
                    Assigned employees
                  </h3>
                  <span className="rounded-full bg-slate-100 px-2.5 py-0.5 text-xs font-semibold text-slate-600">
                    {assignments.length}
                  </span>
                </div>

                {assignments.length === 0 ? (
                  <div className="flex flex-col items-center rounded-xl border border-dashed border-slate-300 px-5 py-8 text-center">
                    <FolderOpen className="h-6 w-6 text-slate-400" />
                    <p className="mt-2 text-sm font-medium text-slate-700">
                      No employees assigned
                    </p>
                    <p className="mt-1 text-xs text-slate-500">
                      Use the form above to give an employee access to this document.
                    </p>
                  </div>
                ) : (
                  <ul className="space-y-2">
                    {assignments.map((assignment) => {
                      const rowBusy = busyKey === `remove-${assignment.user_id}`;
                      return (
                        <li
                          key={assignment.user_id}
                          className="flex items-center justify-between gap-3 rounded-xl border border-slate-200 bg-white px-4 py-3"
                        >
                          <div className="min-w-0">
                            <p className="truncate text-sm font-medium text-slate-800">
                              {assignment.name || assignment.email}
                            </p>
                            <p className="truncate text-xs text-slate-500">
                              {assignment.email}
                              {assignment.assigned_at
                                ? ` · Assigned ${formatDate(assignment.assigned_at)}`
                                : ""}
                            </p>
                          </div>
                          <button
                            type="button"
                            onClick={() => handleRemove(assignment)}
                            disabled={Boolean(busyKey)}
                            className="inline-flex shrink-0 items-center gap-1.5 rounded-lg border border-slate-200 bg-white px-2.5 py-1.5 text-xs font-semibold text-slate-600 transition hover:border-red-200 hover:bg-red-50 hover:text-red-700 disabled:cursor-not-allowed disabled:opacity-50"
                          >
                            {rowBusy ? (
                              <Loader2 className="h-3.5 w-3.5 animate-spin" />
                            ) : (
                              <UserMinus className="h-3.5 w-3.5" />
                            )}
                            Remove
                          </button>
                        </li>
                      );
                    })}
                  </ul>
                )}
              </div>
            </>
          )}
        </div>

        <div className="flex justify-end border-t border-slate-100 px-5 py-3">
          <button
            type="button"
            onClick={onClose}
            disabled={Boolean(busyKey)}
            className="rounded-lg border border-slate-200 bg-white px-3.5 py-2 text-sm font-semibold text-slate-700 transition hover:bg-slate-100 disabled:opacity-50"
          >
            Close
          </button>
        </div>
      </div>
    </div>
  );
}
