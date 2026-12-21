// Shows the login or the notes, depending on what the API says about the session.

import * as api from "./api.js";

const PROLONG_EVERY_MS = 10 * 60 * 1000;

const $ = (id) => document.getElementById(id);

// Decide by the code of an error. The message may change.
const ERRORS = {
  invalid_credentials: () => "The email address or the password is wrong.",
  not_verified: () => "An administrator has to approve your account first.",
  inactive: () => "An administrator has locked your account.",
  password_reset_required: () => "You have to set a new password first.",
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
  for (const id of ["notes", "users", "user-name", "user-rights"]) {
    $(id).replaceChildren();
  }
  $("app").hidden = true;
  $("login").hidden = false;
  $("email").focus();
}

async function showApp({ user, permissions }) {
  $("login").hidden = true;
  $("app").hidden = false;
  $("message").textContent = "";
  $("user-name").textContent = user.name;
  $("user-rights").textContent = user.is_admin ? "administrator" : user.roles.join(", ");

  // This only hides what the user can't do. The API checks the same rights again.
  $("note-form").hidden = !permissions.includes("note:write");
  $("admin").hidden = !user.is_admin;

  await showNotes();
  if (user.is_admin) await showUsers();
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
  element.addEventListener("click", () => attempt(action));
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
