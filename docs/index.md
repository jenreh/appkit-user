---
layout: home
hero:
  name: appkit-user
  text: Authentication for FastAPI, user management for Reflex
  tagline: Two packages with the same login, sessions, roles and users.
  actions:
    - theme: brand
      text: FastAPI apps
      link: /user/fastapi
    - theme: brand
      text: Reflex apps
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
    details: Passwords, GitHub, Microsoft Entra ID and Google.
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

## Two packages

A FastAPI app uses `appkit-auth`. A Reflex app uses `appkit-user`, which installs
`appkit-auth` too.

Both store the users and sessions in your database. When you delete a session, the user is
signed out.

[Choose your package](user/index.md)

</div>

![A FastAPI app uses appkit-auth. A Reflex app uses appkit-user, which uses appkit-auth. appkit-auth stores the users and sessions in your database](https://raw.githubusercontent.com/jenreh/appkit-user/main/docs/diagrams/packages.svg)

</div>

<div class="home-row">
<div>

## In a FastAPI app

You add a dependency to each route that needs a login. The route gets the signed-in user,
or the client gets an error.

Browsers send a cookie. Other clients send a bearer token or a JWT.

[Build an API](user/fastapi.md)

</div>

![A browser sends a cookie, a script a bearer token and another client a JWT. The dependency checks it and runs your route, or answers 401 or 403](https://raw.githubusercontent.com/jenreh/appkit-user/main/docs/diagrams/fastapi.svg)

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

![The browser loads pages, sends events and calls REST routes. Each way has its own guard, and all guards check the session in the database](https://raw.githubusercontent.com/jenreh/appkit-user/main/docs/diagrams/overview.svg)

</div>
