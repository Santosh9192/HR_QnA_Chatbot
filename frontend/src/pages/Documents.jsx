import { useCallback, useEffect, useState } from "react";
import { RefreshCw } from "lucide-react";
import { useOutletContext } from "react-router-dom";

import ConfirmDialog from "../components/ConfirmDialog.jsx";
import DocumentList from "../components/DocumentList.jsx";
import FileUpload from "../components/FileUpload.jsx";
import Header from "../components/Header.jsx";
import { useToast } from "../components/Toast.jsx";
import { useAuth } from "../context/AuthContext.jsx";
import {
  deleteDocument,
  getDocuments,
  reindexDocument,
} from "../services/api.js";

export default function Documents() {
  const { openSidebar } = useOutletContext();
  const { isAdmin } = useAuth();
  const { notify } = useToast();
  const [documents, setDocuments] = useState([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [busyId, setBusyId] = useState(null);
  const [deleteTarget, setDeleteTarget] = useState(null);

  const loadDocuments = useCallback(async ({ silent = false } = {}) => {
    if (!silent) setLoading(true);
    setError("");
    try {
      const data = await getDocuments();
      setDocuments(data.documents || []);
    } catch (loadError) {
      setError(loadError.message || "Could not load the document list.");
    } finally {
      if (!silent) setLoading(false);
    }
  }, []);

  useEffect(() => {
    loadDocuments();
  }, [loadDocuments]);

  const handleDeleteConfirmed = async () => {
    if (!deleteTarget) return;
    const target = deleteTarget;
    setBusyId(target.document_id);
    try {
      await deleteDocument(target.document_id);
      setDeleteTarget(null);
      notify(`${target.filename} deleted.`, "success");
      await loadDocuments({ silent: true });
    } catch (deleteError) {
      notify(deleteError.message || "Could not delete the document.", "error");
      if (deleteError.status === 404) {
        setDeleteTarget(null);
        await loadDocuments({ silent: true });
      }
    } finally {
      setBusyId(null);
    }
  };

  const handleReindex = async (document) => {
    if (!isAdmin) return;
    setBusyId(document.document_id);
    try {
      const result = await reindexDocument(document.document_id);
      notify(
        `${result.filename} reindexed: ${result.total_chunks} chunks.`,
        "success"
      );
    } catch (reindexError) {
      notify(reindexError.message || "Could not reindex the document.", "error");
    } finally {
      setBusyId(null);
      await loadDocuments({ silent: true });
    }
  };

  const totalPages = documents.reduce(
    (total, document) => total + (document.total_pages || 0),
    0
  );
  const totalChunks = documents.reduce(
    (total, document) => total + (document.total_chunks || 0),
    0
  );

  return (
    <>
      <Header
        title={isAdmin ? "Documents" : "HR Documents"}
        description={
          isAdmin
            ? "Upload, reindex and remove HR PDFs. Every upload is available to all employees."
            : "These are the HR documents you can access and ask about."
        }
        onMenu={openSidebar}
        actions={
          <button
            type="button"
            onClick={() => loadDocuments()}
            disabled={loading}
            className="inline-flex items-center gap-2 rounded-lg border border-slate-200 bg-white px-3.5 py-2 text-sm font-semibold text-slate-700 shadow-sm transition hover:border-indigo-300 hover:bg-indigo-50 hover:text-indigo-700 disabled:opacity-60"
          >
            <RefreshCw className={`h-4 w-4 ${loading ? "animate-spin" : ""}`} />
            Refresh
          </button>
        }
      />

      <div className="space-y-6 px-4 py-6 sm:px-6 lg:px-8">
        <div className="relative overflow-hidden rounded-2xl border border-slate-200 bg-white px-5 py-4 shadow-card sm:px-6">
          <span className="absolute inset-y-0 left-0 w-1 bg-indigo-700" />
          <div className="flex flex-wrap items-center gap-x-6 gap-y-2 text-sm">
            <p className="font-semibold text-ink">
              {documents.length} document{documents.length === 1 ? "" : "s"}
            </p>
            <p className="text-slate-500">
              <span className="font-medium text-slate-700">{totalPages}</span> pages
            </p>
            <p className="text-slate-500">
              <span className="font-medium text-slate-700">{totalChunks}</span>{" "}
              searchable chunks
            </p>
          </div>
        </div>

        {isAdmin && (
          <div id="upload">
            <FileUpload onUploaded={() => loadDocuments({ silent: true })} />
          </div>
        )}

        <section>
          <div className="mb-3">
            <h2 className="text-sm font-semibold text-ink">
              {isAdmin ? "Document library" : "HR documents"}
            </h2>
            <p className="text-xs text-slate-500">
              {isAdmin
                ? "Newest uploads appear first. Every uploaded document is available to all employees."
                : "All uploaded documents appear here. The assistant can use all of them."}
            </p>
          </div>
          <DocumentList
            documents={documents}
            loading={loading}
            error={error}
            onRetry={() => loadDocuments()}
            onDelete={isAdmin ? (document) => setDeleteTarget(document) : undefined}
            onReindex={isAdmin ? handleReindex : undefined}
            busyId={busyId}
            emptyTitle={isAdmin ? "No documents yet" : "No documents available"}
            emptyDescription={
              isAdmin
                ? "Upload your first HR PDF to start asking questions about it."
                : "No HR documents are uploaded yet. They will appear here after an admin uploads them."
            }
          />
        </section>
      </div>

      {isAdmin && (
        <ConfirmDialog
          open={Boolean(deleteTarget)}
          title="Delete this document?"
          description={
            deleteTarget
              ? `"${deleteTarget.filename}" and its searchable chunks will be removed. This cannot be undone, and answers will stop using it.`
              : ""
          }
          confirmLabel="Delete document"
          busy={busyId === deleteTarget?.document_id}
          onConfirm={handleDeleteConfirmed}
          onCancel={() => {
            if (!busyId) setDeleteTarget(null);
          }}
        />
      )}
    </>
  );
}
