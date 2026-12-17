import { useEffect, useRef, useState } from "react";
import {
  ArrowUpRight,
  Eraser,
  Loader2,
  MessageSquareText,
  SendHorizontal,
  Sparkles,
} from "lucide-react";

import { useChat } from "../context/ChatContext.jsx";
import ChatMessage from "./ChatMessage.jsx";

const EXAMPLE_QUESTIONS = [
  "What is the annual leave policy?",
  "How many public holidays are provided?",
  "What are the standard working hours?",
  "What is the remote work policy?",
  "What is the attendance policy?",
  "When does the cafeteria open?",
];

function EmptyState({ onAsk }) {
  return (
    <div className="mx-auto flex max-w-2xl flex-col items-center px-4 py-10 text-center sm:py-14">
      <span className="relative flex h-16 w-16 items-center justify-center rounded-2xl bg-gradient-to-br from-accent-600 via-violet2 to-cyan2 text-white shadow-glow">
        <span className="absolute inset-0 animate-ping rounded-2xl bg-accent-500/20" />
        <MessageSquareText className="relative h-7 w-7" />
      </span>
      <h2 className="mt-5 text-lg font-semibold tracking-tight text-ink">
        Ask about your <span className="text-gradient">HR policies</span>
      </h2>
      <p className="mt-1.5 max-w-md text-sm leading-relaxed text-slate-500">
        The assistant answers only from your uploaded PDF documents and shows the
        exact source of every answer.
      </p>

      <div className="mt-6 grid w-full gap-2 sm:grid-cols-2">
        {EXAMPLE_QUESTIONS.map((question) => (
          <button
            key={question}
            type="button"
            onClick={() => onAsk(question)}
            className="group flex items-center justify-between gap-3 rounded-xl border border-slate-200 bg-white px-3.5 py-3 text-left text-xs font-medium text-slate-600 shadow-sm transition-all duration-200 hover:-translate-y-0.5 hover:border-accent-300 hover:bg-accent-50/40 hover:text-ink hover:shadow-lift"
          >
            <span>{question}</span>
            <ArrowUpRight className="h-3.5 w-3.5 shrink-0 text-slate-300 transition group-hover:text-accent-600" />
          </button>
        ))}
      </div>
    </div>
  );
}

function TypingIndicator() {
  return (
    <div className="flex gap-3" aria-live="polite">
      <span className="mt-1 flex h-8 w-8 shrink-0 items-center justify-center rounded-lg bg-gradient-to-br from-accent-600 to-violet2 text-white shadow-md shadow-accent-600/25">
        <Sparkles className="h-4 w-4 animate-pulse" />
      </span>
      <div className="flex items-center gap-2 rounded-2xl rounded-tl-md border border-slate-200 bg-white px-4 py-3 shadow-sm">
        <span className="flex gap-1">
          <span className="typing-dot h-1.5 w-1.5 rounded-full bg-slate-400" />
          <span className="typing-dot h-1.5 w-1.5 rounded-full bg-slate-400" />
          <span className="typing-dot h-1.5 w-1.5 rounded-full bg-slate-400" />
        </span>
        <span className="text-xs text-slate-500">Searching your HR documents…</span>
      </div>
    </div>
  );
}

export default function ChatWindow() {
  const { messages, sending, send, clear } = useChat();
  const [question, setQuestion] = useState("");
  const bottomRef = useRef(null);
  const textareaRef = useRef(null);

  useEffect(() => {
    bottomRef.current?.scrollIntoView({ behavior: "smooth", block: "end" });
  }, [messages, sending]);

  useEffect(() => {
    const element = textareaRef.current;
    if (!element) return;
    element.style.height = "0px";
    element.style.height = `${Math.min(element.scrollHeight, 120)}px`;
  }, [question]);

  const submit = (text) => {
    if (sending) return;
    const value = text ?? question;
    if (!String(value || "").trim()) return;
    setQuestion("");
    send(value);
  };

  const onSubmit = (event) => {
    event.preventDefault();
    submit();
  };

  const onKeyDown = (event) => {
    if (event.key === "Enter" && !event.shiftKey) {
      event.preventDefault();
      submit();
    }
  };

  return (
    <section className="relative flex h-[calc(100dvh-13rem)] min-h-[520px] flex-col overflow-hidden rounded-2xl border border-slate-200 bg-white shadow-card">
      <span className="absolute inset-x-0 top-0 h-0.5 bg-gradient-to-r from-accent-600 via-violet2 to-cyan2" />
      <div className="flex items-center justify-between gap-3 border-b border-slate-100 px-4 py-3.5 sm:px-5">
        <div className="flex items-center gap-2.5">
          <span className="flex h-8 w-8 items-center justify-center rounded-lg bg-gradient-to-br from-accent-600 to-violet2 text-white shadow-md shadow-accent-600/25">
            <Sparkles className="h-4 w-4" />
          </span>
          <div>
            <p className="text-sm font-semibold text-ink">Policy assistant</p>
            <p className="text-[11px] text-slate-500">Answers from your HR PDFs only</p>
          </div>
        </div>
        {messages.length > 0 && (
          <button
            type="button"
            onClick={clear}
            disabled={sending}
            className="inline-flex items-center gap-1.5 rounded-lg px-2.5 py-1.5 text-xs font-semibold text-slate-500 transition hover:bg-slate-100 hover:text-slate-700 disabled:cursor-not-allowed disabled:opacity-50"
          >
            <Eraser className="h-3.5 w-3.5" />
            Clear chat
          </button>
        )}
      </div>

      <div
        className="subtle-scrollbar flex-1 overflow-y-auto px-4 py-5 sm:px-5"
        aria-live="polite"
      >
        {messages.length === 0 && !sending ? (
          <EmptyState onAsk={(value) => submit(value)} />
        ) : (
          <div className="space-y-5">
            {messages.map((message) => (
              <ChatMessage
                key={message.id}
                message={message}
                onRetry={(value) => submit(value)}
              />
            ))}
            {sending && <TypingIndicator />}
          </div>
        )}
        <div ref={bottomRef} />
      </div>

      <form onSubmit={onSubmit} className="border-t border-slate-100 bg-white p-3 sm:p-4">
        <div className="flex items-end gap-2 rounded-xl border border-slate-200 bg-white p-2 shadow-sm transition focus-within:border-accent-400 focus-within:shadow-glow focus-within:ring-2 focus-within:ring-accent-100">
          <textarea
            ref={textareaRef}
            rows={1}
            value={question}
            onChange={(event) => setQuestion(event.target.value)}
            onKeyDown={onKeyDown}
            placeholder="Ask a question about your HR policies…"
            className="subtle-scrollbar max-h-[120px] min-h-[40px] flex-1 resize-none bg-transparent px-2 py-2 text-sm leading-5 text-slate-700 outline-none placeholder:text-slate-400"
            aria-label="Your question"
            disabled={sending}
          />
          <button
            type="submit"
            disabled={!question.trim() || sending}
            className="btn-gradient inline-flex h-10 shrink-0 items-center gap-2 rounded-lg px-3.5 text-sm font-semibold text-white shadow-sm disabled:cursor-not-allowed disabled:opacity-50"
            aria-label="Send question"
          >
            {sending ? (
              <Loader2 className="h-4 w-4 animate-spin" />
            ) : (
              <SendHorizontal className="h-4 w-4" />
            )}
            <span className="hidden sm:inline">Send</span>
          </button>
        </div>
        <p className="mt-2 px-1 text-[11px] text-slate-400">
          Press Enter to send. Press Shift + Enter for a new line.
        </p>
      </form>
    </section>
  );
}
