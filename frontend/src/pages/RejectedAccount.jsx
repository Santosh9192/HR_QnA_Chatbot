import { Link, useLocation } from "react-router-dom";
import { XCircle } from "lucide-react";

import AuthShell from "../components/AuthShell.jsx";

export default function RejectedAccount() {
  const location = useLocation();
  const email = location.state?.email;

  return (
    <AuthShell
      title="Account rejected"
      subtitle="Your employee registration was not approved."
      footer={
        <Link
          to="/login"
          className="font-semibold text-indigo-700 hover:text-indigo-600"
        >
          Back to sign in
        </Link>
      }
    >
      <div className="flex flex-col items-center rounded-xl border border-red-200 bg-red-50 px-5 py-7 text-center">
        <span className="flex h-14 w-14 items-center justify-center rounded-full bg-white text-red-600 shadow-sm ring-1 ring-red-200">
          <XCircle className="h-7 w-7" />
        </span>
        <h2 className="mt-4 text-base font-semibold text-slate-900">
          Your account has been rejected by an admin
        </h2>
        <p className="mt-2 max-w-sm text-sm leading-relaxed text-slate-600">
          You cannot sign in with this account. Contact your HR administrator
          if you think this is a mistake.
        </p>
        {email && (
          <p className="mt-3 rounded-lg bg-white px-3 py-1.5 text-xs font-medium text-slate-700 ring-1 ring-red-200">
            {email}
          </p>
        )}
      </div>
    </AuthShell>
  );
}
