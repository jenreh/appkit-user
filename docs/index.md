---
layout: home
hero:
  name: appkit-user
  text: Login and user management for Reflex and FastAPI
  tagline: Sessions, OAuth, access rules and user administration for your application.
  actions:
    - theme: brand
      text: Get started
      link: /user/
    - theme: alt
      text: FastAPI apps
      link: /user/fastapi
    - theme: alt
      text: Developer guide
      link: /developer/
features:
  - icon: "lucide:log-in"
    title: Login
    details: Passwords, GitHub, Microsoft Entra ID and Google.
    link: /user/oauth
    linkText: Add a provider
  - icon: "lucide:shield-check"
    title: Access rules
    details: Pages, event handlers and REST routes need a valid session by default.
    link: /user/access
    linkText: Protect your app
  - icon: "lucide:users"
    title: User administration
    details: Approve new users, give them roles and lock accounts.
    link: /user/users
    linkText: Manage users
  - icon: "lucide:mail"
    title: Password reset
    details: Reset links by email, with a limit on the number of requests.
    link: /user/passwords
    linkText: Set up emails
  - icon: "lucide:server"
    title: FastAPI
    details: Routers for login, OAuth, passwords and users, without Reflex.
    link: /user/fastapi
    linkText: Build an API
  - icon: "lucide:key-round"
    title: Roles and permissions
    details: Declare in code what each role may do, and check it in your routes.
    link: /user/roles
    linkText: Declare your roles
---

<div class="home-row">
<div>

## How it works

A browser reaches a Reflex app in three ways. appkit-user guards each of them.

- Page loads without a session are sent to the login page.
- Events run only if the caller has a session, or if you marked the handler as public.
- REST routes get the signed-in user, or answer with an error.

The session is a row in your database. When you delete it, the user is signed out.

An API without Reflex uses the package `appkit-auth`. It has the same sessions and users,
and routers for a [FastAPI app](user/fastapi.md) or a [single-page app](user/spa.md).

[Build a first application](user/index.md)

</div>

![The browser loads pages, sends events and calls REST routes. Each way has its own guard, and all guards check the session in the database](diagrams/overview.svg)

</div>
