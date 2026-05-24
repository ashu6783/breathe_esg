// Thin API client. All network access goes through here so auth token and the
// active-org header are attached in exactly one place.
//
// In dev, calls go to /api and Vite proxies to Django (see vite.config.js).
// In production, set VITE_API_BASE to the deployed backend origin.
const BASE = import.meta.env.VITE_API_BASE || "";

function authHeaders() {
  const token = localStorage.getItem("token");
  const orgId = localStorage.getItem("orgId");
  const h = {};
  if (token) h["Authorization"] = `Token ${token}`;
  if (orgId) h["X-Org-Id"] = orgId;
  return h;
}

async function req(path, { method = "GET", body, isForm } = {}) {
  const headers = authHeaders();
  let payload = body;
  if (body && !isForm) {
    headers["Content-Type"] = "application/json";
    payload = JSON.stringify(body);
  }
  const res = await fetch(`${BASE}${path}`, { method, headers, body: payload });
  if (res.status === 204) return null;
  const data = await res.json().catch(() => ({}));
  if (!res.ok) throw Object.assign(new Error(data.detail || res.statusText), { status: res.status, data });
  return data;
}

export const api = {
  login: (username, password) =>
    req("/api/auth/token/", { method: "POST", body: { username, password } }),
  myOrgs: () => req("/api/me/orgs/"),
  summary: () => req("/api/summary/"),
  records: (params = {}) => {
    const q = new URLSearchParams(params).toString();
    return req(`/api/records/${q ? `?${q}` : ""}`);
  },
  record: (id) => req(`/api/records/${id}/`),
  audit: (id) => req(`/api/records/${id}/audit/`),
  approve: (id) => req(`/api/records/${id}/approve/`, { method: "POST" }),
  reject: (id, note) => req(`/api/records/${id}/reject/`, { method: "POST", body: { note } }),
  edit: (id, patch) => req(`/api/records/${id}/edit/`, { method: "POST", body: patch }),
  reopen: (id) => req(`/api/records/${id}/reopen/`, { method: "POST" }),
  batches: () => req("/api/batches/"),
  upload: (source, file) => {
    const fd = new FormData();
    fd.append("source", source);
    fd.append("file", file);
    return req("/api/ingest/upload/", { method: "POST", body: fd, isForm: true });
  },
};
