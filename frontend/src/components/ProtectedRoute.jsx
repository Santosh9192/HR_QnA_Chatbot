import { Loader2, ShieldAlert } from "lucide-react";
import { Link, Navigate, useLocation } from "react-router-dom";

import { useAuth } from "../context/AuthContext.jsx";

export function FullScreenLoader() {
  return (
    <div className="flex min-h-screen items-center justify-center bg-slate-50">
      <div className="flex items-center gap-2.5 rounded-xl border border-slate-200 bg-white px-4 py-3 text-sm font-medium text-slate-600 shadow-card">
        <Loader2 className="h-4 w-4 animate-spin text-indigo-600" />
        Loading your session…
      </div>
    </div>
  );
}

export default function ProtectedRoute({ children }) {
  const { user, initializing } = useAuth();
  const location = useLocation();

  if (initializing) return <FullScreenLoader />;
  if (!user) {
    return (
      <Navigate
        to="/login"
        replace
        state={{ from: `${location.pathname}${location.search}` }}
      />
    );
  }
  return children;
}

export function RoleRoute({ role, children }) {
  const { user, initializing } = useAuth();

  if (initializing) return <FullScreenLoader />;
  if (!user) return <Navigate to="/login" replace />;
  if (user.role !== role) {
    return (
      <div className="flex min-h-[60vh] flex-col items-center justify-center px-4 text-center">
        <span className="flex h-14 w-14 items-center justify-center rounded-2xl bg-red-50 text-red-600 ring-1 ring-red-200">
          <ShieldAlert className="h-7 w-7" />
        </span>
        <h1 className="mt-4 text-lg font-semibold text-slate-900">
          Access denied
        </h1>
        <p className="mt-1 max-w-sm text-sm text-slate-500">
          Your account does not have permission to open this page.
        </p>
        <Link
          to="/"
          className="mt-4 inline-flex items-center rounded-lg bg-indigo-700 px-4 py-2 text-sm font-semibold text-white transition hover:bg-indigo-800"
        >
          Go to your dashboard
        </Link>
      </div>
    );
  }
  return children;
}

export function PublicOnlyRoute({ children }) {
  const { user, initializing } = useAuth();

  if (initializing) return <FullScreenLoader />;
  if (user) return <Navigate to="/" replace />;
  return children;
}
