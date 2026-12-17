import axios from "axios";

const rawBaseUrl = import.meta.env.VITE_API_BASE_URL || "http://localhost:8000";

export const API_BASE_URL = rawBaseUrl.replace(/\/+$/, "");

const commonConfig = {
  baseURL: API_BASE_URL,
  headers: { Accept: "application/json" },
  timeout: 30000,
  withCredentials: true,
};

// Public auth calls must never pass through the retry logic below.
const publicClient = axios.create(commonConfig);

// Protected API calls use this client. The access token stays only in memory.
const client = axios.create(commonConfig);

let accessToken = null;
let refreshPromise = null;
let authExpiredHandler = null;

export class ApiError extends Error {
  constructor(message, { status = 0, detail = "", data = null } = {}) {
    super(message);
    this.name = "ApiError";
    this.status = status;
    this.detail = detail;
    this.data = data;
  }
}

const FRIENDLY_MESSAGES = {
  400: "The request was not valid. Check your input and try again.",
  401: "Your session is not valid. Please sign in again.",
  403: "You do not have permission to do that.",
  404: "The requested item was not found. Refresh the page and try again.",
  409: "This item already exists.",
  413: "The PDF is too large for the server.",
  422: "The request could not be processed. Check your input and try again.",
  429: "Too many attempts. Wait a moment and try again.",
  500: "The server could not complete the request. Try again later.",
  503: "The service is temporarily unavailable. Try again later.",
};

export function setAccessToken(token) {
  accessToken = typeof token === "string" && token.trim() ? token : null;
}

export function clearAccessToken() {
  accessToken = null;
}

export function getAccessToken() {
  return accessToken;
}

export function setAuthExpiredHandler(handler) {
  authExpiredHandler = typeof handler === "function" ? handler : null;
  return () => {
    if (authExpiredHandler === handler) authExpiredHandler = null;
  };
}

function notifyAuthExpired() {
  if (authExpiredHandler) authExpiredHandler();
}

function extractDetail(data) {
  if (!data) return "";
  if (typeof data.detail === "string") return data.detail;
  if (Array.isArray(data.detail)) {
    const messages = data.detail
      .map((item) => (typeof item?.msg === "string" ? item.msg : ""))
      .filter(Boolean);
    return messages.join(" ");
  }
  return "";
}

function normalizeError(error, fallbackMessage) {
  if (error instanceof ApiError) return error;

  if (!axios.isAxiosError(error)) {
    return new ApiError(fallbackMessage);
  }

  if (error.code === "ECONNABORTED") {
    return new ApiError(
      "The server took too long to respond. Try again in a moment."
    );
  }

  if (!error.response) {
    return new ApiError(
      "Cannot reach the backend. Check that the FastAPI server is running on port 8000."
    );
  }

  const status = error.response.status;
  const data = error.response.data;
  const detail = extractDetail(data);
  const serverAnswer =
    data && typeof data.answer === "string" && data.status ? data.answer : "";

  let message = FRIENDLY_MESSAGES[status] || fallbackMessage;
  if (
    detail &&
    [400, 401, 403, 404, 409, 413, 422, 429, 503].includes(status)
  ) {
    message = detail;
  } else if (status === 503 && serverAnswer) {
    message = serverAnswer;
  }

  return new ApiError(message, { status, detail, data });
}

async function run(request, fallbackMessage) {
  try {
    const response = await request();
    return response.data;
  } catch (error) {
    throw normalizeError(error, fallbackMessage);
  }
}

// ---------------------------------------------------------------------------
// Token refresh and retry
// ---------------------------------------------------------------------------

export async function refreshAccessToken() {
  if (!refreshPromise) {
    refreshPromise = publicClient
      .post("/api/auth/refresh", null, { timeout: 15000 })
      .then((response) => {
        const token = response.data?.access_token;
        if (!token) throw new ApiError("The session could not be refreshed.");
        setAccessToken(token);
        return token;
      })
      .finally(() => {
        refreshPromise = null;
      });
  }

  try {
    return await refreshPromise;
  } catch (error) {
    clearAccessToken();
    throw normalizeError(error, "The session could not be refreshed.");
  }
}

client.interceptors.request.use((config) => {
  if (accessToken && !config.skipAuth) {
    config.headers = config.headers || {};
    config.headers.Authorization = `Bearer ${accessToken}`;
  }
  return config;
});

client.interceptors.response.use(
  (response) => response,
  async (error) => {
    const original = error.config;

    if (
      !axios.isAxiosError(error) ||
      error.response?.status !== 401 ||
      !original ||
      original._retry ||
      original.skipAuth
    ) {
      return Promise.reject(error);
    }

    original._retry = true;

    let token;
    try {
      token = await refreshAccessToken();
    } catch {
      clearAccessToken();
      notifyAuthExpired();
      return Promise.reject(error);
    }

    original.headers = original.headers || {};
    original.headers.Authorization = `Bearer ${token}`;

    try {
      return await client(original);
    } catch (retryError) {
      if (retryError.response?.status === 401) {
        clearAccessToken();
        notifyAuthExpired();
      }
      return Promise.reject(retryError);
    }
  }
);

// ---------------------------------------------------------------------------
// Authentication
// ---------------------------------------------------------------------------

export function registerEmployee({ name, email, password }) {
  return run(
    () => publicClient.post("/api/auth/register", { name, email, password }),
    "Could not submit your registration."
  );
}

export async function loginEmployee({ email, password }) {
  const data = await run(
    () => publicClient.post("/api/auth/login", { email, password }),
    "Could not sign in."
  );
  setAccessToken(data.access_token);
  return data;
}

export function logoutSession() {
  clearAccessToken();
  return run(
    () => publicClient.post("/api/auth/logout", null),
    "Could not sign out."
  );
}

export function getCurrentUser() {
  return run(
    () => client.get("/api/auth/me"),
    "Could not load your account."
  );
}

// ---------------------------------------------------------------------------
// Admin: employees and registrations
// ---------------------------------------------------------------------------

export function getPendingRegistrations() {
  return run(
    () => client.get("/api/admin/registrations"),
    "Could not load pending registrations."
  );
}

export function approveRegistration(userId) {
  return run(
    () => client.post(`/api/admin/registrations/${userId}/approve`),
    "Could not approve the registration."
  );
}

export function rejectRegistration(userId) {
  return run(
    () => client.post(`/api/admin/registrations/${userId}/reject`),
    "Could not reject the registration."
  );
}

export function getEmployees() {
  return run(
    () => client.get("/api/admin/users"),
    "Could not load employees."
  );
}

export function createEmployee({ email, password }) {
  return run(
    () => client.post("/api/admin/users", { email, password }),
    "Could not create the employee."
  );
}

export function updateEmployee(userId, payload) {
  return run(
    () => client.patch(`/api/admin/users/${userId}`, payload),
    "Could not update the employee."
  );
}

// ---------------------------------------------------------------------------
// Admin: document assignments
// ---------------------------------------------------------------------------

export function getDocumentAssignments(documentId) {
  return run(
    () => client.get(`/api/admin/documents/${documentId}/assignments`),
    "Could not load document assignments."
  );
}

export function assignDocument(documentId, userId) {
  return run(
    () =>
      client.post(`/api/admin/documents/${documentId}/assignments`, {
        user_id: userId,
      }),
    "Could not assign the document."
  );
}

export function removeDocumentAssignment(documentId, userId) {
  return run(
    () => client.delete(`/api/admin/documents/${documentId}/assignments/${userId}`),
    "Could not remove the assignment."
  );
}

// ---------------------------------------------------------------------------
// Documents
// ---------------------------------------------------------------------------

export function getDocuments() {
  return run(
    () => client.get("/api/documents"),
    "Could not load the document list."
  );
}

export function uploadDocument(file, onProgress) {
  const form = new FormData();
  form.append("file", file);

  return run(
    () =>
      client.post("/api/documents/upload", form, {
        timeout: 180000,
        onUploadProgress: (event) => {
          if (!onProgress || !event.total) return;
          const percent = Math.round((event.loaded * 100) / event.total);
          onProgress(Math.min(percent, 100));
        },
      }),
    `Could not upload ${file.name}.`
  );
}

export function deleteDocument(documentId) {
  return run(
    () => client.delete(`/api/documents/${documentId}`),
    "Could not delete the document."
  );
}

export function reindexDocument(documentId) {
  return run(
    () => client.post(`/api/documents/${documentId}/reindex`, null, {
      timeout: 180000,
    }),
    "Could not reindex the document."
  );
}

// ---------------------------------------------------------------------------
// Chat and health
// ---------------------------------------------------------------------------

export function askQuestion(question) {
  return run(
    () => client.post("/api/chat", { question }, { timeout: 180000 }),
    "Could not get an answer from the assistant."
  );
}

export function checkHealth() {
  return run(
    () => publicClient.get("/api/health", { timeout: 6000 }),
    "Could not reach the backend."
  );
}
