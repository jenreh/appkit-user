"""Package-local browser helper; no external assets or CDN are required."""

import json
from functools import cache
from importlib.resources import files
from typing import Any, Literal

_MESSAGES = {
    "cancelled": "Die Passkey-Anfrage wurde abgebrochen oder ist abgelaufen.",
    "unsupported": "Passkeys werden in diesem Browser nicht unterstützt. Bitte verwenden Sie einen unterstützten Browser mit HTTPS.",
}
_FAILURE = "Die Passkey-Anfrage ist fehlgeschlagen. Bitte versuchen Sie es erneut."


@cache
def _source() -> str:
    return files("appkit_user.authentication").joinpath("passkeys.js").read_text()


def browser_script(
    options: dict[str, Any], operation: Literal["create", "get", "autofill"]
) -> str:
    # Names can contain Reflex Var markers. Keep them literal when call_script
    # builds its event; JavaScript restores the characters inside the JSON.
    encoded = json.dumps(options).replace("<", "\\u003c").replace(">", "\\u003e")
    return f"({_source()})({encoded}, {json.dumps(operation)})"


def browser_error(answer: dict[str, Any]) -> str:
    return _MESSAGES.get(str(answer.get("error", "")), _FAILURE)
