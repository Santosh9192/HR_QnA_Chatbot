import { Navigate, Route, Routes } from "react-router-dom";

import AppLayout from "./components/AppLayout.jsx";
import ProtectedRoute, {
  PublicOnlyRoute,
  RoleRoute,
} from "./components/ProtectedRoute.jsx";
import { ToastProvider } from "./components/Toast.jsx";
import { AuthProvider, useAuth } from "./context/AuthContext.jsx";
import AdminDashboard from "./pages/admin/AdminDashboard.jsx";
import AdminEmployees from "./pages/admin/AdminEmployees.jsx";
import AdminRegistrations from "./pages/admin/AdminRegistrations.jsx";
import Chat from "./pages/Chat.jsx";
import Documents from "./pages/Documents.jsx";
import EmployeeDashboard from "./pages/EmployeeDashboard.jsx";
import Login from "./pages/Login.jsx";
import PendingApproval from "./pages/PendingApproval.jsx";
import RejectedAccount from "./pages/RejectedAccount.jsx";
import Register from "./pages/Register.jsx";
import Settings from "./pages/Settings.jsx";

function RoleHome() {
  const { isAdmin } = useAuth();
  return isAdmin ? <AdminDashboard /> : <EmployeeDashboard />;
}

export default function App() {
  return (
    <AuthProvider>
      <ToastProvider>
        <Routes>
          <Route
            path="login"
            element={
              <PublicOnlyRoute>
                <Login />
              </PublicOnlyRoute>
            }
          />
          <Route
            path="register"
            element={
              <PublicOnlyRoute>
                <Register />
              </PublicOnlyRoute>
            }
          />
          <Route path="pending" element={<PendingApproval />} />
          <Route path="rejected" element={<RejectedAccount />} />

          <Route
            element={
              <ProtectedRoute>
                <AppLayout />
              </ProtectedRoute>
            }
          >
            <Route index element={<RoleHome />} />
            <Route path="chat" element={<Chat />} />
            <Route path="documents" element={<Documents />} />
            <Route path="settings" element={<Settings />} />
            <Route
              path="admin/registrations"
              element={
                <RoleRoute role="admin">
                  <AdminRegistrations />
                </RoleRoute>
              }
            />
            <Route
              path="admin/employees"
              element={
                <RoleRoute role="admin">
                  <AdminEmployees />
                </RoleRoute>
              }
            />
          </Route>

          <Route path="*" element={<Navigate to="/" replace />} />
        </Routes>
      </ToastProvider>
    </AuthProvider>
  );
}
