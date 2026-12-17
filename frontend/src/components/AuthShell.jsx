import { ShieldCheck } from "lucide-react";

import ThemeToggle from "./ThemeToggle.jsx";

export default function AuthShell({ title, subtitle, children, footer }) {
  return (
    <div className="flex min-h-screen flex-col bg-slate-50">
      <header className="flex items-center justify-between border-b border-slate-200 bg-white px-4 py-3.5 sm:px-8">
        <span className="flex items-center gap-2.5">
          <span className="flex h-9 w-9 items-center justify-center rounded-lg bg-indigo-700 text-white">
            <ShieldCheck className="h-5 w-5" />
          </span>
          <span className="leading-tight">
            <span className="block text-sm font-semibold text-slate-900">
              HR Policy Assistant
            </span>
            <span className="block text-[11px] font-medium uppercase tracking-wider text-slate-400">
              Secure employee portal
            </span>
          </span>
        </span>
        <ThemeToggle variant="icon" />
      </header>

      <main className="flex flex-1 items-center justify-center px-4 py-10 sm:px-6">
        <div className="w-full max-w-md">
          <div className="rounded-2xl border border-slate-200 bg-white p-6 shadow-card sm:p-8">
            <div className="mb-6">
              <h1 className="text-2xl font-semibold tracking-tight text-slate-900">
                {title}
              </h1>
              {subtitle && (
                <p className="mt-1.5 text-sm leading-relaxed text-slate-500">
                  {subtitle}
                </p>
              )}
            </div>
            {children}
          </div>
          {footer && (
            <div className="mt-5 text-center text-sm text-slate-500">{footer}</div>
          )}
        </div>
      </main>

      <footer className="border-t border-slate-200 bg-white px-4 py-3 text-center text-[11px] text-slate-400">
        Answers come only from uploaded HR documents.
      </footer>
    </div>
  );
}
