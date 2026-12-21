"""Administration of users. Only administrators may use it."""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Annotated

from fastapi import APIRouter, Depends, Path, Query, status

from appkit_auth.fastapi.dependencies import require_admin
from appkit_auth.fastapi.errors import api_error, documented, no_store
from appkit_auth.fastapi.schemas import (
    RoleResponse,
    UserCreateRequest,
    UserResponse,
    UserUpdateRequest,
)
from appkit_auth.users import (
    EmailAlreadyUsedError,
    UnknownRoleError,
    UserCreate,
    UserNotFoundError,
    UserUpdate,
    WeakPasswordError,
)
from appkit_auth.wiring import get_access_policy, get_user_service

__all__ = ["users_router"]

users_router = APIRouter(
    tags=["users"],
    dependencies=[Depends(require_admin), Depends(no_store)],
    responses=documented(401, 403),
)

# The ids are 32-bit integers in the database.
type _UserId = Annotated[int, Path(ge=1, le=2**31 - 1)]


@users_router.get("/users", operation_id="users_list")
async def list_users(
    limit: Annotated[int, Query(ge=1, le=200)] = 200,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> list[UserResponse]:
    """Users ordered by email address."""
    return [
        UserResponse.of(user)
        for user in await get_user_service().list_users(limit, offset)
    ]


@users_router.post(
    "/users",
    operation_id="users_create",
    status_code=status.HTTP_201_CREATED,
    responses=documented(409, 422),
)
async def create_user(body: UserCreateRequest) -> UserResponse:
    async with _translated_errors():
        user = await get_user_service().create(UserCreate(**body.model_dump()))
    return UserResponse.of(user)


@users_router.get(
    "/users/{user_id}", operation_id="users_get", responses=documented(404)
)
async def get_user(user_id: _UserId) -> UserResponse:
    async with _translated_errors():
        return UserResponse.of(await get_user_service().get(user_id))


@users_router.patch(
    "/users/{user_id}",
    operation_id="users_update",
    responses=documented(404, 409, 422),
)
async def update_user(user_id: _UserId, body: UserUpdateRequest) -> UserResponse:
    """Change a user. A new password or lost rights end the user's sessions."""
    async with _translated_errors():
        user = await get_user_service().update(user_id, UserUpdate(**body.model_dump()))
    return UserResponse.of(user)


@users_router.delete(
    "/users/{user_id}",
    operation_id="users_delete",
    status_code=status.HTTP_204_NO_CONTENT,
    responses=documented(404),
)
async def delete_user(user_id: _UserId) -> None:
    async with _translated_errors():
        await get_user_service().delete(user_id)


@users_router.post(
    "/users/{user_id}/approve", operation_id="users_approve", responses=documented(404)
)
async def approve_user(user_id: _UserId) -> UserResponse:
    """Give a user who signed up with OAuth access to the app."""
    async with _translated_errors():
        return UserResponse.of(await get_user_service().approve(user_id))


@users_router.get("/roles", operation_id="roles_list")
async def list_roles() -> list[RoleResponse]:
    """The roles that the app declares."""
    return [RoleResponse.of(role) for role in get_access_policy().roles]


@asynccontextmanager
async def _translated_errors() -> AsyncIterator[None]:
    try:
        yield
    except UserNotFoundError as error:
        raise api_error(404, "user_not_found", str(error)) from error
    except EmailAlreadyUsedError as error:
        raise api_error(409, "email_used", str(error)) from error
    except UnknownRoleError as error:
        raise api_error(422, "unknown_role", str(error)) from error
    except WeakPasswordError as error:
        raise api_error(
            422, "invalid_password", str(error), rules=error.rules
        ) from error
