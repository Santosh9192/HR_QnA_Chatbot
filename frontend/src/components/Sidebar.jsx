import { useEffect, useState } from "react";
import { NavLink } from "react-router-dom";
import {
  Files,
  LayoutDashboard,
  Loader2,
  LogOut,
  MessageSquareText,
  Settings,
  ShieldCheck,
  Sparkles,
  UserCheck,
  Users,
  X,
} from "lucide-react";

import { useAuth } from "../context/AuthContext.jsx";
import { checkHealth } from "../services/api.js";
import ThemeToggle from "./ThemeToggle.jsx";

const ADMIN_NAV_ITEMS = [
  { to: "/", label: "Dashboard", icon: LayoutDashboard, end: true },
  { to: "/admin/registrations", label: "Pending approvals", icon: UserCheck },
  { to: "/admin/employees", label: "Employees", icon: Users },
  { to: "/documents", label: "Documents", icon: Files },
  { to: "/chat", label: "AI Chat", icon: MessageSquareText },
  { to: "/settings", label: "Settings", icon: Settings },
];

const EMPLOYEE_NAV_ITEMS = [
  { to: "/", label: "Dashboard", icon: LayoutDashboard, end: true },
  { to: "/chat", label: "AI Chat", icon: MessageSquareText },
  { to: "/documents", label: "My Documents", icon: Files },
  { to: "/settings", label: "Settings", icon: Settings },
];

function ConnectionBadge({ status, onRetry }) {
  const styles = {
    checking: {
      dot: "bg-slate-400",
      text: "Checking backend…",
      tone: "text-slate-500",
    },
    online: {
      dot: "bg-emerald-500",
      text: "Backend connected",
      tone: "text-slate-600",
    },
    offline: {
      dot: "bg-red-500",
      text: "Backend offline",
      tone: "text-red-600",
    },
  }[status];

  return (
    <button
      type="button"
      onClick={onRetry}
      className="group flex w-full items-center gap-2.5 rounded-lg px-2 py-2 text-left transition hover:bg-slate-50"
      title="Check the backend connection again"
    >
      <span className="relative flex h-2.5 w-2.5">
        {status === "online" && (
          <span
            className={`absolute inline-flex h-full w-full animate-ping rounded-full opacity-60 ${styles.dot}`}
          />
        )}
        {status === "checking" && (
          <span
            className={`absolute inline-flex h-full w-full rounded-full opacity-40 ${styles.dot}`}
          />
        )}
        <span
          className={`relative inline-flex h-2.5 w-2.5 rounded-full ${styles.dot}`}
        />
      </span>
      <span className={`text-xs font-medium ${styles.tone}`}>{styles.text}</span>
    </button>
  );
}

export default function Sidebar({ open, onClose }) {
  const { user, isAdmin, logout } = useAuth();
  const [connection, setConnection] = useState("checking");
  const [refreshKey, setRefreshKey] = useState(0);
  const [loggingOut, setLoggingOut] = useState(false);

  const navItems = isAdmin ? ADMIN_NAV_ITEMS : EMPLOYEE_NAV_ITEMS;

  useEffect(() => {
    let active = true;

    async function ping() {
      try {
        await checkHealth();
        if (active) setConnection("online");
      } catch {
        if (active) setConnection("offline");
      }
    }

    ping();
    const timer = setInterval(ping, 30000);
    return () => {
      active = false;
      clearInterval(timer);
    };
  }, [refreshKey]);

  const retryConnection = () => {
    setConnection("checking");
    setRefreshKey((key) => key + 1);
  };

  const handleLogout = async () => {
    if (loggingOut) return;
    setLoggingOut(true);
    try {
      await logout();
    } finally {
      setLoggingOut(false);
      onClose?.();
    }
  };

  return (
    <>
      <div
        className={`fixed inset-0 z-40 bg-black/50 backdrop-blur-[2px] transition-opacity lg:hidden ${
          open ? "opacity-100" : "pointer-events-none opacity-0"
        }`}
        onClick={onClose}
        aria-hidden="true"
      />
      <aside
        className={`fixed inset-y-0 left-0 z-50 flex w-72 flex-col border-r border-slate-200/70 bg-white/95 backdrop-blur-xl transition-transform duration-200 dark:bg-surface/95 lg:translate-x-0 ${
          open ? "translate-x-0 shadow-2xl" : "-translate-x-full"
        }`}
        aria-label="Main navigation"
      >
        <div className="flex h-20 items-center justify-between border-b border-slate-100 px-5">
          <NavLink to="/" className="group flex items-center gap-3" onClick={onClose}>
            <span className="relative flex h-10 w-10 items-center justify-center rounded-xl bg-gradient-to-br from-indigo-700 to-indigo-500 text-white shadow-glow">
              <ShieldCheck className="h-5 w-5" />
            </span>
            <span className="leading-tight">
              <span className="block text-[15px] font-semibold tracking-tight text-ink">
                HR Policy Assistant
              </span>
              <span className="flex items-center gap-1 text-[11px] font-medium uppercase tracking-[0.12em] text-slate-400">
                <Sparkles className="h-3 w-3 text-indigo-500" />
                {isAdmin ? "Admin workspace" : "Employee portal"}
              </span>
            </span>
          </NavLink>
          <button
            type="button"
            onClick={onClose}
            className="rounded-lg p-2 text-slate-500 transition hover:bg-slate-100 lg:hidden"
            aria-label="Close navigation"
          >
            <X className="h-5 w-5" />
          </button>
        </div>

        <nav className="flex-1 space-y-1 overflow-y-auto px-3 py-5">
          <p className="px-3 pb-2 text-[11px] font-semibold uppercase tracking-[0.14em] text-slate-400">
            Workspace
          </p>
          {navItems.map(({ to, label, icon: Icon, end }) => (
            <NavLink
              key={to}
              to={to}
              end={end}
              onClick={onClose}
              className={({ isActive }) =>
                `group relative flex items-center gap-3 rounded-xl px-3 py-2.5 text-sm font-medium transition-colors duration-200 ${
                  isActive
                    ? "bg-indigo-700 text-white shadow-lg shadow-indigo-700/20"
                    : "text-slate-600 hover:bg-slate-100 hover:text-ink"
                }`
              }
            >
              {({ isActive }) => (
                <>
                  <span
                    className={`flex h-7 w-7 items-center justify-center rounded-lg ${
                      isActive
                        ? "bg-white/15 text-white"
                        : "bg-slate-100 text-slate-500 group-hover:bg-white group-hover:text-indigo-600"
                    }`}
                  >
                    <Icon className="h-[17px] w-[17px]" />
                  </span>
                  {label}
                </>
              )}
            </NavLink>
          ))}
        </nav>

        <div className="space-y-2.5 border-t border-slate-100 p-4">
          <ThemeToggle />

          <div className="rounded-xl border border-slate-200 bg-slate-50 p-3.5">
            <div className="flex items-center gap-2">
              <span className="flex h-8 w-8 shrink-0 items-center justify-center rounded-full bg-indigo-700 text-xs font-semibold text-white">
                {(user?.email || "?").slice(0, 1).toUpperCase()}
              </span>
              <div className="min-w-0 flex-1">
                <p
                  className="truncate text-xs font-semibold text-slate-700"
                  title={user?.email}
                >
                  {user?.email}
                </p>
                <p className="text-[10px] font-medium uppercase tracking-wide text-slate-400">
                  {user?.role === "admin" ? "Administrator" : "Employee"}
                </p>
              </div>
            </div>
            <button
              type="button"
              onClick={handleLogout}
              disabled={loggingOut}
              className="mt-2.5 inline-flex w-full items-center justify-center gap-1.5 rounded-lg border border-slate-200 bg-white px-3 py-2 text-xs font-semibold text-slate-700 transition hover:border-red-200 hover:bg-red-50 hover:text-red-700 disabled:opacity-60"
            >
              {loggingOut ? (
                <Loader2 className="h-3.5 w-3.5 animate-spin" />
              ) : (
                <LogOut className="h-3.5 w-3.5" />
              )}
              {loggingOut ? "Signing out…" : "Sign out"}
            </button>
          </div>

          <div className="rounded-xl border border-slate-200 bg-slate-50 p-3">
            <div className="flex items-center gap-2">
              <ShieldCheck className="h-4 w-4 text-indigo-600" />
              <p className="text-xs font-semibold text-slate-700">
                Private by design
              </p>
            </div>
            <p className="mt-1 text-[11px] leading-relaxed text-slate-500">
              Answers use only the HR documents your account can access.
            </p>
            <div className="mt-1 border-t border-slate-200 pt-1">
              <ConnectionBadge status={connection} onRetry={retryConnection} />
            </div>
          </div>
        </div>
      </aside>
    </>
  );
}
