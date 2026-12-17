import { Link, useLocation } from "react-router-dom";
import { Clock, MailCheck } from "lucide-react";

import AuthShell from "../components/AuthShell.jsx";

export default function PendingApproval() {
  const location = useLocation();
  const email = location.state?.email;
  const justRegistered = Boolean(location.state?.justRegistered);

  return (
    <AuthShell
      title="Pending approval"
      subtitle="Your account is waiting for an admin to approve it."
      footer={
        <Link
          to="/login"
          className="font-semibold text-indigo-700 hover:text-indigo-600"
        >
          Back to sign in
        </Link>
      }
    >
      <div className="flex flex-col items-center rounded-xl border border-amber-200 bg-amber-50 px-5 py-7 text-center">
        <span className="flex h-14 w-14 items-center justify-center rounded-full bg-white text-amber-600 shadow-sm ring-1 ring-amber-200">
          <Clock className="h-7 w-7" />
        </span>
        <h2 className="mt-4 text-base font-semibold text-slate-900">
          {justRegistered
            ? "Registration received"
            : "Your account is pending approval"}
        </h2>
        <p className="mt-2 max-w-sm text-sm leading-relaxed text-slate-600">
          An admin must approve your employee account before you can sign in.
          You will be able to sign in after approval.
        </p>
        {email && (
          <p className="mt-3 flex items-center gap-1.5 rounded-lg bg-white px-3 py-1.5 text-xs font-medium text-slate-700 ring-1 ring-amber-200">
            <MailCheck className="h-3.5 w-3.5 text-amber-600" />
            {email}
          </p>
        )}
      </div>

      <div className="mt-5 space-y-2 rounded-xl border border-slate-200 bg-slate-50 px-4 py-3 text-sm text-slate-600">
        <p className="font-medium text-slate-700">What happens next?</p>
        <ol className="list-inside list-decimal space-y-1 text-xs leading-relaxed">
          <li>The admin reviews your registration in the admin dashboard.</li>
          <li>After approval, sign in with your email and password.</li>
          <li>After approval, you can use all HR documents in the assistant.</li>
        </ol>
      </div>
    </AuthShell>
  );
}
