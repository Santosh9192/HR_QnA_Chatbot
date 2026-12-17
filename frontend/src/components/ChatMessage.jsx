import {
  AlertTriangle,
  FileQuestion,
  RotateCcw,
  ShieldAlert,
  Sparkles,
} from "lucide-react";

import SourceReference from "./SourceReference.jsx";

export function isConflictAnswer(response) {
  return (
    response?.status === "answered" &&
    /^the documents conflict:/i.test((response.answer || "").trim())
  );
}

export default function ChatMessage({ message, onRetry }) {
  if (message.role === "user") {
    return (
      <div className="flex justify-end animate-fade-in-up">
        <div className="max-w-[85%] rounded-2xl rounded-br-md bg-gradient-to-br from-accent-600 via-accent-600 to-violet2 px-4 py-2.5 text-sm leading-relaxed text-white shadow-md shadow-accent-600/20">
          <p className="whitespace-pre-wrap break-words">{message.content}</p>
        </div>
      </div>
    );
  }

  if (message.error) {
    return (
      <div className="flex gap-3 animate-fade-in-up">
        <AssistantAvatar />
        <div className="min-w-0 flex-1 rounded-2xl rounded-tl-md border border-red-200 bg-red-50 px-4 py-3">
          <p className="flex items-center gap-2 text-sm font-semibold text-red-800">
            <ShieldAlert className="h-4 w-4" />
            The question could not be answered
          </p>
          <p className="mt-1 text-sm leading-relaxed text-red-700">{message.error}</p>
          {message.question && onRetry && (
            <button
              type="button"
              onClick={() => onRetry(message.question)}
              className="mt-2.5 inline-flex items-center gap-1.5 rounded-lg border border-red-200 bg-white px-2.5 py-1.5 text-xs font-semibold text-red-700 transition hover:bg-red-100"
            >
              <RotateCcw className="h-3.5 w-3.5" />
              Try again
            </button>
          )}
        </div>
      </div>
    );
  }

  const response = message.response || {};
  const conflict = isConflictAnswer(response);
  const noEvidence =
    response.status === "no_evidence" || response.status === "unsupported";

  return (
    <div className="flex gap-3 animate-fade-in-up">
      <AssistantAvatar />
      <div className="min-w-0 flex-1">
        <div className="mb-1 flex items-center gap-2">
          <p className="text-xs font-semibold text-slate-700">HR Policy Assistant</p>
          {conflict && (
            <span className="inline-flex items-center gap-1 rounded-full bg-amber-50 px-2 py-0.5 text-[10px] font-semibold text-amber-700 ring-1 ring-inset ring-amber-600/10">
              <AlertTriangle className="h-3 w-3" />
              Conflicting policies
            </span>
          )}
        </div>

        <div
          className={`rounded-2xl rounded-tl-md border bg-white px-4 py-3 shadow-card ${
            conflict ? "border-amber-200" : "border-slate-200"
          }`}
        >
          {conflict && (
            <div className="mb-3 flex gap-2 rounded-lg border border-amber-200 bg-amber-50 px-3 py-2 text-xs leading-relaxed text-amber-800">
              <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0" />
              <p>
                The documents give different values for this policy. Both are shown
                below. Check with HR before you act on either value.
              </p>
            </div>
          )}

          {noEvidence && (
            <div className="mb-3 flex gap-2 rounded-lg border border-slate-200 bg-slate-50 px-3 py-2 text-xs leading-relaxed text-slate-600">
              <FileQuestion className="mt-0.5 h-4 w-4 shrink-0 text-slate-400" />
              <p>No matching evidence was found in the uploaded HR documents.</p>
            </div>
          )}

          <p className="whitespace-pre-wrap break-words text-sm leading-relaxed text-slate-700">
            {response.answer}
          </p>

          <SourceReference sources={response.sources} />
        </div>
      </div>
    </div>
  );
}

function AssistantAvatar() {
  return (
    <span className="mt-0.5 flex h-8 w-8 shrink-0 items-center justify-center rounded-lg bg-gradient-to-br from-accent-600 to-violet2 text-white shadow-md shadow-accent-600/25">
      <Sparkles className="h-4 w-4" />
    </span>
  );
}
