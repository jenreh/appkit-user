---
layout: home
hero:
  name: appkit-user
  text: Login and user management for Reflex
  tagline: Sessions, OAuth, access rules and an admin page for your Reflex application.
  actions:
    - theme: brand
      text: Get started
      link: /user/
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
---

<div class="home-row">
<div>

## How it works

A browser reaches a Reflex app in three ways. appkit-user guards each of them.

- Page loads without a session are sent to the login page.
- Events run only if the caller has a session, or if you marked the handler as public.
- REST routes get the signed-in user, or answer with an error.

The session is a row in your database. When you delete it, the user is signed out.

[Build a first application](user/index.md)

</div>

![The browser loads pages, sends events and calls REST routes. Each way has its own guard, and all guards check the session in the database](diagrams/overview.svg)

</div>
