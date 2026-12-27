"""The profile uses the example's passkey settings and authenticated session."""

from appkit_auth.configuration import get_auth_config
from appkit_auth.wiring import get_login_service, get_passkey_service


async def test_profile_can_start_adding_a_passkey(
    database: None, demo_password: str
) -> None:
    result = await get_login_service().login("erin@example.com", demo_password)
    assert result.session is not None

    service = get_passkey_service()
    assert await service.list_passkeys(result.session.token) == []
    issued = await service.begin_registration(result.session.token, "example-tab")

    assert issued.options["rp"] == {"id": "localhost", "name": "Team notes"}
    assert issued.options["user"]["name"] == "erin@example.com"
    assert issued.options["authenticatorSelection"]["residentKey"] == "required"


def test_passkeys_allow_both_documented_frontend_addresses() -> None:
    config = get_auth_config().passkeys

    assert config is not None
    assert set(config.origins) == {"http://localhost:3000", "http://localhost:8010"}
