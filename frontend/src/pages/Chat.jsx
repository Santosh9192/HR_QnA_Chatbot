import { Link, useOutletContext } from "react-router-dom";
import { Files } from "lucide-react";

import ChatWindow from "../components/ChatWindow.jsx";
import Header from "../components/Header.jsx";
import { useAuth } from "../context/AuthContext.jsx";

export default function Chat() {
  const { openSidebar } = useOutletContext();
  const { isAdmin } = useAuth();

  return (
    <>
      <Header
        title="AI Chat"
        description={
          isAdmin
            ? "Ask a question and get an answer from all uploaded HR documents."
            : "Ask a question and get an answer from all uploaded HR documents."
        }
        onMenu={openSidebar}
        actions={
          <Link
            to="/documents"
            className="inline-flex items-center gap-2 rounded-lg border border-slate-200 bg-white px-3.5 py-2 text-sm font-semibold text-slate-700 shadow-sm transition hover:border-accent-300 hover:bg-accent-50 hover:text-accent-700"
          >
            <Files className="h-4 w-4" />
            {isAdmin ? "Manage documents" : "View documents"}
          </Link>
        }
      />

      <div className="px-4 py-6 sm:px-6 lg:px-8">
        <div className="mx-auto max-w-5xl">
          <ChatWindow />
        </div>
      </div>
    </>
  );
}
