async function (options, operation) {
  if (!window.isSecureContext || !window.PublicKeyCredential || !navigator.credentials) {
    return {error: "unsupported"};
  }
  const decode = (value) => Uint8Array.from(
    atob(value.replace(/-/g, "+").replace(/_/g, "/") + "=".repeat((4 - value.length % 4) % 4)),
    (char) => char.charCodeAt(0)
  );
  const encode = (value) => btoa(Array.from(new Uint8Array(value), (byte) => String.fromCharCode(byte)).join(""))
    .replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/, "");
  // A browser runs one passkey request at a time, so a new one ends the last.
  window.appkitPasskeyRequest?.abort();
  const request = new AbortController();
  window.appkitPasskeyRequest = request;
  const autofill = operation === "autofill";
  let expired = false;
  let timer;
  try {
    if (autofill) {
      if (!(await PublicKeyCredential.isConditionalMediationAvailable?.())) return {error: "unsupported"};
      if (!document.querySelector('input[autocomplete~="webauthn"]')) return {error: "gone"};
      // The suggestion waits until the user picks it, longer than a challenge lives.
      timer = setTimeout(() => { expired = true; request.abort(); }, Math.max(options.timeout - 10000, 10000));
    }
    options.challenge = decode(options.challenge);
    if (operation === "create") {
      options.user.id = decode(options.user.id);
      options.excludeCredentials = (options.excludeCredentials || []).map((item) => ({...item, id: decode(item.id)}));
    } else {
      options.allowCredentials = (options.allowCredentials || []).map((item) => ({...item, id: decode(item.id)}));
    }
    const credential = await navigator.credentials[autofill ? "get" : operation]({
      publicKey: options, signal: request.signal, ...(autofill ? {mediation: "conditional"} : {})
    });
    if (!credential) return {error: "cancelled"};
    const response = {clientDataJSON: encode(credential.response.clientDataJSON)};
    if (operation === "create") {
      response.attestationObject = encode(credential.response.attestationObject);
      response.transports = credential.response.getTransports ? credential.response.getTransports() : [];
    } else {
      response.authenticatorData = encode(credential.response.authenticatorData);
      response.signature = encode(credential.response.signature);
      response.userHandle = credential.response.userHandle ? encode(credential.response.userHandle) : null;
    }
    return {credential: {id: credential.id, rawId: encode(credential.rawId), type: credential.type,
      response, clientExtensionResults: credential.getClientExtensionResults()}};
  } catch (error) {
    if (expired) return {error: "expired"};
    return {error: error.name === "NotAllowedError" || error.name === "AbortError" ? "cancelled" : "failed"};
  } finally {
    clearTimeout(timer);
  }
}
