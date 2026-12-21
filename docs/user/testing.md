# Testing your app

## Settings

`appkit_user.authentication.states` needs registered settings when it is imported.
The pytest plugin of
[appkit-commons](https://github.com/jenreh/appkit-commons/blob/main/docs/user/testing.md)
registers them before your tests are imported. Switch it on in the `conftest.py`
in the top folder of your project:

```python
pytest_plugins = ["appkit_commons.testing"]
```

## Users

A `User` is not verified by default, which means that it waits for approval. Set
`is_verified` for a user who has access:

```python
from appkit_auth.users import User

user = User(user_id=1, name="Ada", email="ada@example.com", is_verified=True)
```

## REST routes

Replace `require_session` in your FastAPI app to test a route without a database:

```python
from appkit_auth.fastapi import require_session
from fastapi import FastAPI
from fastapi.testclient import TestClient

app = FastAPI()
app.include_router(router)
app.dependency_overrides[require_session] = lambda: user


def test_me() -> None:
    assert TestClient(app).get("/api/me").json() == {"name": "Ada"}
```

For a route with `RequiredAdmin` replace `require_admin`, and for `CurrentSession`
replace `current_session`.

## Guarded handlers

The decorators set an attribute on the handler. With it you can test that nobody
removed the guard:

```python
from appkit_user.authentication.decorators import GUARD_ATTRIBUTE


def test_delete_report_is_for_admins() -> None:
    handler = ReportState.event_handlers["delete_report"]
    assert getattr(handler.fn, GUARD_ATTRIBUTE) == "requires_admin"
```

## Path prefix

`set_public_path_prefix` serves the app below a [path prefix](path-prefix.md) for
one test:

```python
import pytest
from appkit_auth.public_path import public_path
from appkit_user.testing import set_public_path_prefix


def test_logo_below_a_prefix(monkeypatch: pytest.MonkeyPatch) -> None:
    set_public_path_prefix(monkeypatch, "/crm")
    assert public_path("/img/logo.svg") == "/crm/img/logo.svg"
```
