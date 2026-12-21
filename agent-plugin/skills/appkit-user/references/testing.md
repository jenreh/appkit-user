# Testing code that uses appkit-auth or appkit-user

## Contents

- [Settings](#settings)
- [Guarded handlers](#guarded-handlers)
- [REST routes](#rest-routes)
- [Services and the database](#services-and-the-database)
- [Path prefix](#path-prefix)

The examples test the modules from [access-control.md](access-control.md).

## Settings

`appkit_user.authentication.states` needs registered settings at import. The pytest
plugin of appkit-commons registers them before the tests are imported. Switch it on
in the `conftest.py` in the top folder of the project:

```python
# conftest.py
pytest_plugins = ["appkit_commons.testing"]
```

A FastAPI app has only `appkit-auth`. Add the plugin that registers its settings:
`["appkit_commons.testing", "appkit_auth.testing"]`. Both need
`uv add --dev pytest pytest-asyncio faker`, and `httpx2` for the `TestClient`.

Build an approved user with `User(..., is_verified=True)`. The default is `False`,
which means that the user waits for approval and is refused everywhere.

## Guarded handlers

Only for Reflex apps.

The decorators set `GUARD_ATTRIBUTE` on the handler. Test that nobody removed the
guard, and that every handler of an admin state is covered:

```python
# tests/test_guards.py
from appkit_user.authentication.access import is_admin_state, is_public_handler
from appkit_user.authentication.decorators import GUARD_ATTRIBUTE

from app.access_examples import LandingState, ReportAdminState
from app.reports import ReportState


def test_purge_is_for_admins() -> None:
    handler = ReportState.event_handlers["purge"]
    assert getattr(handler.fn, GUARD_ATTRIBUTE) == "requires_admin"


def test_admin_state_is_closed() -> None:
    assert is_admin_state(ReportAdminState)


def test_landing_page_works_without_a_session() -> None:
    handler = LandingState.event_handlers["set_email"]
    assert is_public_handler(LandingState, handler.fn)
```

## REST routes

Replace `require_session` to test a route without a database. It also covers
`require_role` and `require_permission`. `RequiredAdmin` and `CurrentSession` ask the
database themselves, so replace `require_admin` and `current_session` for them:

```python
# tests/test_api.py
from appkit_auth.fastapi import require_admin, require_session
from appkit_auth.users import User
from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient

from app.api import router


def client(**fields: object) -> TestClient:
    user = User(user_id=1, name="Ada", email="a@x.com", is_verified=True, **fields)

    def admin() -> User:
        if not user.is_admin:
            raise HTTPException(403)
        return user

    api = FastAPI()
    api.include_router(router)
    api.dependency_overrides[require_session] = lambda: user
    api.dependency_overrides[require_admin] = admin
    return TestClient(api)


def test_me() -> None:
    assert client().get("/api/me").json() == {"name": "Ada"}


def test_only_admins_delete_reports() -> None:
    assert client().delete("/api/reports/1").status_code == 403
    assert client(is_admin=True).delete("/api/reports/1").status_code == 204


def test_route_is_closed_without_a_session() -> None:
    api = FastAPI()
    api.include_router(router)  # no override: the real check runs
    assert TestClient(api).get("/api/me").status_code == 401
```

A test without an override runs the real check, which reads the registered settings. It
fails with `LookupError: No AuthConfiguration is registered` unless `conftest.py` loads
the plugins of [Settings](#settings), or the test imports the module of the app that
registers them.

## Services and the database

The fixture `auth_database` of `appkit_auth.testing` lets all services work on a new
SQLite database in memory, so a test needs no mocks:

```python
# tests/test_invite.py
import pytest
from appkit_auth.wiring import get_user_service

from demo.invite import invite


@pytest.mark.asyncio
@pytest.mark.usefixtures("auth_database")
async def test_invited_user_is_approved() -> None:
    user_id = await invite("ada@example.com")
    assert user_id is not None
    assert (await get_user_service().get(user_id)).is_verified
```

Patch names where 2.0 has them, e.g. `patch("appkit_auth.wiring.get_user_service")`.

## Path prefix

`set_public_path_prefix` serves the app below a prefix for one test. A FastAPI app imports
it from `appkit_auth.testing` instead:

```python
# tests/test_prefix.py
import pytest
from appkit_auth.public_path import public_path
from appkit_user.testing import set_public_path_prefix


def test_logo_below_a_prefix(monkeypatch: pytest.MonkeyPatch) -> None:
    set_public_path_prefix(monkeypatch, "/knai")
    assert public_path("/img/logo.svg") == "/knai/img/logo.svg"
```

The cookie name and storage keys are fixed at import, so this helper doesn't change
them. Test those in a fresh interpreter:

```python
# tests/test_storage_key.py
import subprocess
import sys

SCRIPT = """
from appkit_commons.registry import service_registry
from appkit_user.configuration import AuthenticationConfiguration

service_registry().register(
    AuthenticationConfiguration(
        server_url="http://x", server_port=0, storage_key_prefix="knai_"
    )
)
from app.storage_examples import RESULT_STORAGE_KEY

print(RESULT_STORAGE_KEY)
"""


def test_storage_key_has_the_prefix() -> None:
    result = subprocess.run(
        [sys.executable, "-c", SCRIPT], capture_output=True, text=True, check=True
    )
    assert result.stdout.splitlines()[-1] == "knai_my-result"
```
