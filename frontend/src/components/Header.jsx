import { Menu } from "lucide-react";

import ThemeToggle from "./ThemeToggle.jsx";

export default function Header({ title, description, actions, onMenu }) {
  return (
    <header className="glass sticky top-0 z-20 border-b border-slate-200/70">
      <div className="h-0.5 w-full bg-gradient-to-r from-accent-600 via-violet2 to-cyan2 opacity-80" />
      <div className="flex flex-col gap-4 px-4 py-5 sm:px-6 lg:flex-row lg:items-center lg:justify-between lg:px-8">
        <div className="flex items-start gap-3">
          <button
            type="button"
            onClick={onMenu}
            className="mt-0.5 rounded-lg border border-slate-200 bg-white p-2 text-slate-600 shadow-sm transition hover:border-accent-300 hover:text-accent-600 lg:hidden"
            aria-label="Open navigation"
          >
            <Menu className="h-5 w-5" />
          </button>
          <div>
            <h1 className="text-xl font-semibold tracking-tight text-ink sm:text-2xl">
              {title}
            </h1>
            {description && (
              <p className="mt-1 max-w-2xl text-sm text-slate-500">{description}</p>
            )}
          </div>
        </div>
        <div className="flex flex-wrap items-center gap-2 sm:pl-0">
          {actions}
          <span className="lg:hidden">
            <ThemeToggle variant="icon" />
          </span>
        </div>
      </div>
    </header>
  );
}
