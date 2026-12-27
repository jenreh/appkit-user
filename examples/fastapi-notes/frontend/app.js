// Shows the login or the notes, depending on what the API says about the session.

import * as api from "./api.js";
import { createPasskey, getPasskey, signalPasskeys, suggestPasskey } from "./passkeys.js";

const PROLONG_EVERY_MS = 10 * 60 * 1000;

const $ = (id) => document.getElementById(id);

// Decide by the code of an error. The message may change.
const ERRORS = {
  invalid_credentials: () => "The email address or the password is wrong.",
  not_verified: () => "An administrator has to approve your account first.",
  inactive: () => "An administrator has locked your account.",
  password_reset_required: () => "You have to set a new password first.",
  invalid_credential: () => "This passkey could not sign you in. Try again or use your password.",
  unknown_credential: () => "This app does not know this passkey. Use another one or your password.",
  already_registered: () => "This passkey is already registered. Try another device.",
  invalid_name: () => "Give the passkey a name between 1 and 100 characters.",
  reauthentication_required: () => "Sign out and in again, then repeat this.",
  last_passkey: () => "Without a password you need a synced or a second passkey.",
  locked: ({ retryAfter }) =>
    `Too many failed logins. Try again in ${Math.ceil(retryAfter / 60)} minutes.`,
  permission_denied: () => "Your role does not allow this.",
  not_your_note: () => "Only the author can delete this note.",
};

function errorText(error) {
  return ERRORS[error.code]?.(error) ?? error.message;
}

// --- Login and logout ---------------------------------------------------------------

function showLogin() {
  // Nobody should see the data of the last user.
  for (const id of ["notes", "users", "user-name", "user-rights", "profile-name", "profile-email", "passkeys"]) {
    $(id).replaceChildren();
  }
  $("app").hidden = true;
  $("login").hidden = false;
  $("passkey-form").reset();
  $("message").textContent = "";
  $("email").focus();
  offerPasskey();
}

async function passkeyLogin(requestId, options, credential) {
  try {
    return await api.passkeyLogin(requestId, credential);
  } catch (error) {
    if (error.code === "unknown_credential") {
      signalPasskeys("signalUnknownCredential", { rpId: options.rpId, credentialId: credential.id });
    }
    throw error;
  }
}

// Signs in with a passkey that the user picks in the autofill of the email field.
async function offerPasskey() {
  try {
    const { request_id, options } = await api.passkeyLoginOptions();
    const credential = await suggestPasskey(options);
    if (credential) await showApp(await passkeyLogin(request_id, options, credential));
  } catch (error) {
    // Dismissed, replaced by the button, expired or turned off: the form still works.
    if (error.code === "invalid_credential") $("login-error").textContent = errorText(error);
  }
}

async function showApp({ user, permissions }) {
  $("login").hidden = true;
  $("app").hidden = false;
  $("message").textContent = "";
  $("user-name").textContent = user.name;
  $("user-rights").textContent = user.is_admin ? "administrator" : user.roles.join(", ");
  $("profile-name").textContent = user.name;
  $("profile-email").textContent = user.email;

  // This only hides what the user can't do. The API checks the same rights again.
  $("note-form").hidden = !permissions.includes("note:write");
  $("admin").hidden = !user.is_admin;

  await showNotes();
  if (user.is_admin) await showUsers();
  await showPage();
}

$("login-form").addEventListener("submit", async (event) => {
  event.preventDefault();
  $("login-error").textContent = "";
  try {
    const session = await api.login($("email").value, $("password").value);
    await showApp(session);
  } catch (error) {
    $("login-error").textContent = errorText(error);
  } finally {
    $("password").value = "";
  }
});

$("logout").addEventListener("click", () => attempt(async () => {
  await api.logout();
  showLogin();
}));

$("passkey-login").addEventListener("click", async () => {
  $("login-error").textContent = "";
  $("passkey-login").disabled = true;
  try {
    const { request_id, options } = await api.passkeyLoginOptions();
    const credential = await getPasskey(options);
    await showApp(await passkeyLogin(request_id, options, credential));
  } catch (error) {
    $("login-error").textContent = errorText(error);
  } finally {
    $("passkey-login").disabled = false;
  }
});

// --- Profile ------------------------------------------------------------------------

async function showPage() {
  const profile = window.location.hash === "#profile";
  $("notes-view").hidden = profile;
  $("profile-view").hidden = !profile;
  for (const page of ["notes", "profile"]) {
    $(page + "-link").setAttribute("aria-current", page === (profile ? "profile" : "notes") ? "page" : "false");
  }
  if (profile) await showPasskeys();
}

window.addEventListener("hashchange", () => {
  if (!$("app").hidden) attempt(showPage);
});

async function showPasskeys() {
  const passkeys = await api.listPasskeys();
  $("passkeys").replaceChildren(...passkeys.map(passkeyItem));
  $("no-passkeys").hidden = passkeys.length > 0;
  $("delete-all-passkeys").hidden = passkeys.length === 0;
  signalPasskeys("signalAllAcceptedCredentials", await api.acceptedPasskeys());
}

$("passkey-form").addEventListener("submit", (event) => {
  event.preventDefault();
  const submit = $("passkey-form").querySelector("button[type=submit]");
  if (submit.disabled) return;
  submit.disabled = true;
  attempt(async () => {
    try {
      const name = $("passkey-name").value.trim();
      if (!name) throw new Error("Give the passkey a name.");
      const { request_id, options } = await api.passkeyRegistrationOptions();
      const credential = await createPasskey(options);
      await api.registerPasskey(request_id, credential, name);
      $("passkey-name").value = "";
      await showPasskeys();
    } finally {
      submit.disabled = false;
    }
  });
});

$("delete-all-passkeys").addEventListener("click", () => attempt(async () => {
  if (!window.confirm("Delete all your passkeys in this app?")) return;
  await api.deleteAllPasskeys();
  await showPasskeys();
}));

function passkeyItem(key) {
  const created = new Date(key.created).toLocaleDateString();
  const used = key.last_used_at ? new Date(key.last_used_at).toLocaleString() : "never";
  const item = listItem(key.name, `Added ${created} · Last used: ${used}`);
  const actions = document.createElement("div");
  actions.className = "row";
  actions.append(
    button("Rename", `Rename ${key.name}`, () => editPasskey(item, key, actions)),
    button("Delete", `Delete ${key.name}`, async () => {
      if (!window.confirm(`Delete the passkey "${key.name}"?`)) return;
      await api.deletePasskey(key.id);
      await showPasskeys();
    }),
  );
  item.append(actions);
  return item;
}

function editPasskey(item, key, actions) {
  actions.hidden = true;
  const form = document.createElement("form");
  form.className = "row";
  const input = document.createElement("input");
  input.value = key.name;
  input.maxLength = 100;
  input.required = true;
  input.setAttribute("aria-label", `New name for ${key.name}`);
  const save = document.createElement("button");
  save.type = "submit";
  save.textContent = "Save";
  const cancel = button("Cancel", `Cancel renaming ${key.name}`, () => {
    form.remove();
    actions.hidden = false;
    actions.querySelector("button").focus();
  });
  form.append(input, save, cancel);
  form.addEventListener("submit", (event) => {
    event.preventDefault();
    if (save.disabled) return;
    save.disabled = true;
    attempt(async () => {
      try {
        await api.renamePasskey(key.id, input.value.trim());
        await showPasskeys();
      } finally {
        save.disabled = false;
      }
    });
  });
  item.append(form);
  input.focus();
  input.select();
}

// --- Notes --------------------------------------------------------------------------

async function showNotes() {
  const notes = await api.listNotes();
  $("notes").replaceChildren(...notes.map(noteItem));
  $("no-notes").hidden = notes.length > 0;
}

function noteItem(note) {
  const item = listItem(note.text, note.author);
  if (note.can_delete) {
    item.append(button("Delete", `Delete the note "${note.text}"`, async () => {
      await api.deleteNote(note.note_id);
      await showNotes();
    }));
  }
  return item;
}

$("note-form").addEventListener("submit", (event) => {
  event.preventDefault();
  attempt(async () => {
    await api.addNote($("note-text").value);
    $("note-text").value = "";
    await showNotes();
  });
});

// --- Users, only for administrators -------------------------------------------------

async function showUsers() {
  const users = await api.listUsers();
  $("users").replaceChildren(...users.map(userItem));
}

function userItem(user) {
  const rights = user.is_admin ? "administrator" : user.roles.join(", ");
  const item = listItem(user.name, `${user.email}, ${rights}`);
  if (!user.is_verified) {
    item.append(button("Approve", `Approve ${user.name}`, async () => {
      await api.approveUser(user.user_id);
      await showUsers();
    }));
  }
  return item;
}

// --- Helpers ------------------------------------------------------------------------

// Run an action and show its error above the notes.
async function attempt(action) {
  $("message").textContent = "";
  try {
    await action();
  } catch (error) {
    $("message").textContent = errorText(error);
  }
}

// `textContent` shows the text as it is. `innerHTML` would run scripts in a note.
function listItem(title, subtitle) {
  const item = document.createElement("li");
  const text = document.createElement("div");
  const first = document.createElement("p");
  const second = document.createElement("small");
  first.textContent = title;
  second.textContent = subtitle;
  text.append(first, second);
  item.append(text);
  return item;
}

function button(label, description, action) {
  const element = document.createElement("button");
  element.type = "button";
  element.className = "quiet";
  element.textContent = label;
  element.setAttribute("aria-label", description);
  element.addEventListener("click", () => attempt(async () => {
    element.disabled = true;
    try {
      await action();
    } finally {
      element.disabled = false;
    }
  }));
  return element;
}

// A session ends 25 minutes after the last prolongation. Prolong it only while the user
// works with the page.
function keepSessionAlive() {
  let active = false;
  for (const name of ["pointerdown", "keydown"]) {
    window.addEventListener(name, () => (active = true));
  }
  setInterval(() => {
    if (!active || $("app").hidden) return;
    active = false;
    attempt(api.prolongSession);
  }, PROLONG_EVERY_MS);
}

// --- Start --------------------------------------------------------------------------

api.whenSignedOut(showLogin);
keepSessionAlive();
try {
  // After a reload, the cookie may still belong to a valid session.
  await showApp(await api.currentSession());
} catch (error) {
  showLogin();
  if (error.code !== "not_authenticated") $("login-error").textContent = errorText(error);
}
