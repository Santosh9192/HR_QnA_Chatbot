import { useEffect, useState } from "react";
import { Moon, Sun } from "lucide-react";

import { getTheme, initTheme, toggleTheme, watchTheme } from "../services/theme.js";

// Set the theme before React mounts so the first paint has the right colors.
initTheme();

export default function ThemeToggle({ variant = "sidebar" }) {
  const [theme, setTheme] = useState(getTheme);
  const isDark = theme === "dark";

  useEffect(() => watchTheme(setTheme), []);

  if (variant === "icon") {
    return (
      <button
        type="button"
        onClick={() => setTheme(toggleTheme())}
        className="rounded-lg border border-slate-200 bg-white p-2 text-slate-600 shadow-sm transition hover:border-accent-300 hover:text-accent-600"
        aria-label={isDark ? "Switch to light theme" : "Switch to dark theme"}
        title={isDark ? "Light theme" : "Dark theme"}
      >
        {isDark ? <Sun className="h-4 w-4" /> : <Moon className="h-4 w-4" />}
      </button>
    );
  }

  return (
    <button
      type="button"
      onClick={() => setTheme(toggleTheme())}
      className="flex w-full items-center justify-between rounded-xl border border-slate-200 bg-white px-3 py-2 text-xs font-semibold text-slate-600 transition hover:border-accent-300 hover:text-accent-600"
      aria-label={isDark ? "Switch to light theme" : "Switch to dark theme"}
      aria-pressed={isDark}
    >
      <span className="flex items-center gap-2">
        <span className="relative flex h-5 w-5 items-center justify-center">
          <Sun
            className={`absolute h-4 w-4 text-amber-500 transition-all duration-300 ${
              isDark ? "rotate-90 scale-0 opacity-0" : "rotate-0 scale-100 opacity-100"
            }`}
          />
          <Moon
            className={`absolute h-4 w-4 text-accent-600 transition-all duration-300 ${
              isDark ? "rotate-0 scale-100 opacity-100" : "-rotate-90 scale-0 opacity-0"
            }`}
          />
        </span>
        {isDark ? "Dark theme" : "Light theme"}
      </span>
      <span
        className={`flex h-5 w-9 items-center rounded-full p-0.5 transition-colors ${
          isDark ? "bg-accent-600" : "bg-slate-200"
        }`}
      >
        <span
          className={`h-4 w-4 rounded-full bg-white shadow-sm transition-transform duration-300 ${
            isDark ? "translate-x-4" : "translate-x-0"
          }`}
        />
      </span>
    </button>
  );
}
