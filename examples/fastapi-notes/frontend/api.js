// All calls to the API go through this file.

const API = "/api";

// Runs when the API answers that there is no valid session. app.js sets it.
let onSignedOut = () => {};

export function whenSignedOut(callback) {
  onSignedOut = callback;
}

// The browser adds the session cookie by itself, because the page and the API have the
// same address. Scripts can't read this cookie. A frontend with another address needs
// `credentials: "include"` here, see docs/user/spa.md.
async function call(method, path, body) {
  const response = await fetch(API + path, {
    method,
    headers: body ? { "Content-Type": "application/json" } : {},
    body: body ? JSON.stringify(body) : undefined,
  });
  if (response.ok) {
    return response.status === 204 ? null : response.json();
  }
  const { detail } = await response.json().catch(() => ({}));
  if (detail?.code === "not_authenticated") onSignedOut();
  throw Object.assign(new Error(detail?.message ?? "The request failed."), {
    code: detail?.code ?? "unknown",
    retryAfter: Number(response.headers.get("Retry-After")),
  });
}

// These routes come from appkit-auth.
export const login = (email, password) =>
  call("POST", "/auth/login", { email, password });
export const logout = () => call("POST", "/auth/logout");
export const currentSession = () => call("GET", "/auth/me");
export const prolongSession = () => call("POST", "/auth/session/prolong");
export const listUsers = () => call("GET", "/users");
export const approveUser = (id) => call("POST", `/users/${id}/approve`);
export const passkeyLoginOptions = () => call("POST", "/auth/passkeys/login/options");
export const passkeyLogin = (request_id, credential) =>
  call("POST", "/auth/passkeys/login/verify", { request_id, credential });
export const listPasskeys = () => call("GET", "/auth/passkeys");
export const acceptedPasskeys = () => call("GET", "/auth/passkeys/accepted");
export const passkeyRegistrationOptions = () => call("POST", "/auth/passkeys/register/options");
export const registerPasskey = (request_id, credential, name) =>
  call("POST", "/auth/passkeys/register/verify", { request_id, credential, name });
export const renamePasskey = (id, name) => call("PATCH", `/auth/passkeys/${id}`, { name });
export const deletePasskey = (id) => call("DELETE", `/auth/passkeys/${id}`);
export const deleteAllPasskeys = () => call("DELETE", "/auth/passkeys");

// These routes are in notes_api/routes.py.
export const listNotes = () => call("GET", "/notes");
export const addNote = (text) => call("POST", "/notes", { text });
export const deleteNote = (id) => call("DELETE", `/notes/${id}`);
