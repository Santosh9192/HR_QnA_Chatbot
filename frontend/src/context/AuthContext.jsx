import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useState,
} from "react";

import {
  clearAccessToken,
  getCurrentUser,
  loginEmployee,
  logoutSession,
  refreshAccessToken,
  setAccessToken,
  setAuthExpiredHandler,
} from "../services/api.js";

const AuthContext = createContext(null);

export function AuthProvider({ children }) {
  const [user, setUser] = useState(null);
  const [initializing, setInitializing] = useState(true);

  useEffect(() => {
    let active = true;

    async function restoreSession() {
      try {
        await refreshAccessToken();
        const currentUser = await getCurrentUser();
        if (active) setUser(currentUser);
      } catch {
        if (active) {
          clearAccessToken();
          setUser(null);
        }
      } finally {
        if (active) setInitializing(false);
      }
    }

    restoreSession();

    return () => {
      active = false;
    };
  }, []);

  useEffect(() => {
    return setAuthExpiredHandler(() => {
      clearAccessToken();
      setUser(null);
    });
  }, []);

  const login = useCallback(async ({ email, password }) => {
    const data = await loginEmployee({ email, password });
    setAccessToken(data.access_token);
    setUser(data.user);
    return data.user;
  }, []);

  const logout = useCallback(async () => {
    try {
      await logoutSession();
    } catch {
      // Local sign-out must still complete if the server cannot be reached.
    } finally {
      clearAccessToken();
      setUser(null);
    }
  }, []);

  const value = useMemo(
    () => ({
      user,
      initializing,
      isAuthenticated: Boolean(user),
      isAdmin: user?.role === "admin",
      isEmployee: user?.role === "employee",
      login,
      logout,
      setUser,
    }),
    [user, initializing, login, logout]
  );

  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}

export function useAuth() {
  const context = useContext(AuthContext);
  if (!context) {
    throw new Error("useAuth must be used inside AuthProvider.");
  }
  return context;
}
