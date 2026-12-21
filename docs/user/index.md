# Choose your package

This project has two packages. The framework of your app decides which one you install.

![A FastAPI app uses appkit-auth. A Reflex app uses appkit-user, which uses appkit-auth. appkit-auth stores the users and sessions in your database](../diagrams/packages.svg)

| Your app | Install | Start with |
| --- | --- | --- |
| A REST API made with [FastAPI](https://fastapi.tiangolo.com) | `appkit-auth` | [FastAPI apps](fastapi.md) |
| A single-page app, e.g. made with React, with a FastAPI backend | `appkit-auth` in the backend | [FastAPI apps](fastapi.md), then [Single-page apps](spa.md) |
| A web app made with [Reflex](https://reflex.dev) | `appkit-user` | [Reflex apps](reflex.md) |

To see a finished app first, start one of the [example apps](../examples/index.md).

## What each package has

| | `appkit-auth` | `appkit-user` |
| --- | --- | --- |
| Made for | FastAPI | Reflex |
| Login with a password or with OAuth | REST routes | Login page |
| Password reset | REST routes | Pages |
| User administration | REST routes | User table with dialogs |
| Protects | Each route with a dependency | Page loads, events and REST routes |
| Bearer tokens and JWTs for other clients | Yes | Through `appkit-auth` |
| Needs Reflex | No | Yes |

`appkit-user` installs `appkit-auth` in the same version, and both use the same services.
The rules for passwords, sessions and roles, the tables and the settings are therefore the
same.

## REST routes in a Reflex app

A Reflex app can have its own REST routes. Protect them with the
[dependencies of appkit-auth](fastapi.md#protect-your-routes). You don't have to install
anything else.

## Coming from version 1

Version 1 had only the package `appkit-user`. [Migrate to 2.0](migration-2.0.md) lists what
to change.
