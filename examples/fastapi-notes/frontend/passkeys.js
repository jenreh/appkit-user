// WebAuthn uses binary values. The API sends and receives those values as base64url.
// The private key stays in the authenticator; only its public response goes to the API.

const decode = (value) => Uint8Array.from(
  atob(value.replace(/-/g, "+").replace(/_/g, "/") + "=".repeat((4 - value.length % 4) % 4)),
  (char) => char.charCodeAt(0),
);

const encode = (value) => btoa(
  Array.from(new Uint8Array(value), (byte) => String.fromCharCode(byte)).join(""),
).replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/, "");

export const createPasskey = (options) => credential(options, "create");
export const getPasskey = (options) => credential(options, "get");

// Lists saved passkeys in the autofill of a field with `autocomplete="... webauthn"`.
// Resolves only when the user picks one.
export async function suggestPasskey(options) {
  if (!(await window.PublicKeyCredential?.isConditionalMediationAvailable?.())) return null;
  return credential(options, "get", "conditional");
}

// Tell the passkey provider what the server knows, so that it stops offering deleted
// passkeys. Not every browser can, and Safari 26 may never answer, so don't wait.
export function signalPasskeys(method, data) {
  window.PublicKeyCredential?.[method]?.(data)?.catch(() => {});
}

// A browser runs one passkey request at a time, so a new one ends the last.
let running;

async function credential(options, operation, mediation) {
  if (!window.isSecureContext || !window.PublicKeyCredential || !navigator.credentials) {
    throw Object.assign(new Error("Passkeys need a supported browser on HTTPS or localhost."), {
      code: "unsupported",
    });
  }
  const publicKey = { ...options, challenge: decode(options.challenge) };
  if (operation === "create") {
    publicKey.user = { ...options.user, id: decode(options.user.id) };
    publicKey.excludeCredentials = (options.excludeCredentials ?? []).map(binaryId);
  } else {
    publicKey.allowCredentials = (options.allowCredentials ?? []).map(binaryId);
  }
  running?.abort();
  running = new AbortController();
  let result;
  try {
    result = await navigator.credentials[operation]({
      publicKey, signal: running.signal, ...(mediation && { mediation }),
    });
  } catch (error) {
    // The message below is for users. This tells a developer what the browser refused.
    console.warn("Passkey request failed:", error.name, error.message);
    const cancelled = ["NotAllowedError", "AbortError"].includes(error.name);
    throw Object.assign(new Error(cancelled
      ? "The passkey request was cancelled or timed out. Try again when you are ready."
      : `The browser could not use this passkey (${error.name}). Try another device or sign in with your password.`), {
      code: cancelled ? "cancelled" : "failed",
    });
  }
  if (!result) throw new Error("No passkey was selected.");
  const response = { clientDataJSON: encode(result.response.clientDataJSON) };
  if (operation === "create") {
    response.attestationObject = encode(result.response.attestationObject);
    response.transports = result.response.getTransports?.() ?? [];
  } else {
    response.authenticatorData = encode(result.response.authenticatorData);
    response.signature = encode(result.response.signature);
    response.userHandle = result.response.userHandle ? encode(result.response.userHandle) : null;
  }
  return {
    id: result.id, rawId: encode(result.rawId), type: result.type,
    response, clientExtensionResults: result.getClientExtensionResults(),
  };
}

function binaryId(item) {
  return { ...item, id: decode(item.id) };
}
