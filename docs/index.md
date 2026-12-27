---
layout: home
hero:
  name: appkit-user
  text: Authentication for FastAPI, user management for Reflex
  tagline: Add login, roles and user administration to your app without building them yourself.
  actions:
    - theme: brand
      text: FastAPI quick start
      link: /user/fastapi
    - theme: brand
      text: Reflex quick start
      link: /user/reflex
    - theme: alt
      text: Choose your package
      link: /user/
features:
  - icon: "lucide:server"
    title: appkit-auth for FastAPI
    details: REST routes for login and users, and dependencies that protect your routes. It does not need Reflex.
    link: /user/fastapi
    linkText: Build an API
  - icon: "lucide:app-window"
    title: appkit-user for Reflex
    details: Login pages, a user table, and guards for pages and events. It uses appkit-auth.
    link: /user/reflex
    linkText: Build a Reflex app
  - icon: "lucide:log-in"
    title: Login
    details: Passwords, passkeys, GitHub, Microsoft Entra ID and Google.
    link: /user/oauth
    linkText: Add a provider
  - icon: "lucide:key-round"
    title: Roles and permissions
    details: Declare in code what each role may do, and check it in your routes.
    link: /user/roles
    linkText: Declare your roles
  - icon: "lucide:mail"
    title: Password reset
    details: Reset links by email, with a limit on the number of requests.
    link: /user/passwords
    linkText: Set up emails
  - icon: "lucide:panels-top-left"
    title: Single-page apps
    details: Sign in from the browser with a cookie that scripts can't read.
    link: /user/spa
    linkText: Connect a frontend
---

<div class="home-row">
<div>

## In a FastAPI app

You add a dependency to each route that needs a login. The route gets the signed-in user,
or the client gets an error.

Browsers send a cookie. Other clients send a bearer token or a JWT.

[Build an API](user/fastapi.md)

</div>

![A browser sends a cookie, a script a bearer token and another client a JWT. The dependency checks it and runs your route, or answers 401 or 403](diagrams/fastapi.svg)

</div>

<div class="home-row">
<div>

## In a Reflex app

A browser reaches a Reflex app in three ways. `appkit-user` guards each of them.

- Page loads without a session are sent to the login page.
- Events run only if the caller has a session, or if you marked the handler as public.
- REST routes get the signed-in user, or answer with an error.

[Build a Reflex app](user/reflex.md)

</div>

![The browser loads pages, sends events and calls REST routes. Each way has its own guard, and all guards check the session in the database](diagrams/overview.svg)

</div>

<div class="home-row">
<div>

## Six ways to sign in

People, scripts and other apps don't sign in the same way. You can offer each of them the
login that fits, and all six work with your FastAPI routes.

- People use a password, a passkey or their account at GitHub, Microsoft or Google.
- A script signs in as a user. Its token ends like the session of a browser.
- A JWT is checked without the database. It works for 5 minutes, then the client
  refreshes it.
- Another app gets its own permissions. It reaches only the routes that you open for apps.

[Passkeys](user/passkeys.md) · [OAuth login](user/oauth.md) · [JWT](user/fastapi.md#jwt) · [Apps without a user](user/clients.md)

</div>

![People sign in with a password, a passkey or an OAuth account. Scripts use a bearer token. Programs use a JWT, or a client id and secret](diagrams/info-sign-in.svg)

</div>

<div class="home-row">
<div>

## Safe without extra work

The limits for passwords, logins and sessions apply from the first start. You don't have to
write or switch on anything.

- The database holds only a hash of each password.
- A login page can't be used to try passwords without end, because failed logins lock the
  email address for a while.
- The reset page always shows the same answer, so nobody learns which addresses are
  registered.
- A new password ends all sessions of the user.

You can change most of the values in the [configuration](user/configuration.md).

</div>

![12 characters for a password, a lock after 5 failed logins, sessions that end after 25 minutes without use, reset links that work for 30 minutes, 6 old passwords refused and a 10 minute limit for passkey changes](diagrams/info-defaults.svg)

</div>
