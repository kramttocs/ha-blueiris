"""The integration's errors: each has a translated message, and says what the forms and Connection Health call it."""

from __future__ import annotations

from homeassistant.exceptions import HomeAssistantError

from .helpers.const import DOMAIN


def translated[E: HomeAssistantError](kind: type[E], key: str, **placeholders: str) -> E:
    """Make an error that shows one of the translated messages."""
    return kind(translation_domain=DOMAIN, translation_key=key, translation_placeholders=placeholders or None)


class BlueIrisError(HomeAssistantError):
    """A failure with Blue Iris.

    Its own text is for the log, which is also written before Home Assistant has loaded the translations.
    """

    key = ""
    text = ""
    form_error = "cannot_connect"
    health = "server_unreachable"

    def __init__(self, text: str = "", **placeholders: str) -> None:
        """Take the text for the log, and what the translated message names."""
        text = text or self.text
        super().__init__(
            *([text] if text else []),
            translation_domain=DOMAIN,
            translation_key=self.key,
            translation_placeholders=placeholders or None,
        )


class BlueIrisConnectionError(BlueIrisError):
    """Blue Iris could not be reached, or gave no reply (network, timeout, restart)."""

    key = "no_reply"


class BlueIrisResponseError(BlueIrisError):
    """Blue Iris sent a reply the integration could not read."""

    key = "reply_unreadable"
    form_error = "unreadable_reply"
    health = "unreadable_reply"


class BlueIrisServerError(BlueIrisError):
    """Blue Iris, or a proxy before it, answered a read with an HTTP error."""

    key = "server_error"
    form_error = "server_error"
    health = "server_error"

    def __init__(self, status: int) -> None:
        """Name the HTTP status."""
        super().__init__(f"Blue Iris answered with an error (HTTP {status})", status=str(status))


class BlueIrisRedirectError(BlueIrisError):
    """The configured address answered with a redirect, which is not followed: it could repeat or misdirect a request."""

    key = "redirected"
    form_error = "redirected"
    health = "server_error"
    text = "The Blue Iris address answers with a redirect to another address; set that address with Reconfigure"


class BlueIrisAuthError(BlueIrisError):
    """Blue Iris rejected the username or password at a fresh login."""

    key = "login_rejected"
    form_error = "invalid_auth"
    health = "auth_failed"


class BlueIrisRefusedError(BlueIrisError):
    """Blue Iris answered that it would not carry out the request, giving its reason."""

    key = "refused"
    form_error = "server_error"
    health = "server_error"

    def __init__(self, cmd: object, reason: object) -> None:
        """Name the request and Blue Iris's reason."""
        self.reason = str(reason or "no reason given")
        super().__init__(cmd=str(cmd), reason=self.reason)


class BlueIrisNoImageError(BlueIrisError):
    """Blue Iris answered a request for an image with something else: nothing, a page, or a video."""

    key = "not_an_image"
    text = "Blue Iris answered without a picture"


class BlueIrisClosedError(BlueIrisError):
    """The integration was unloaded, so this request was not sent."""

    key = "closed"
    text = "The Blue Iris integration was reloaded or removed, so nothing was sent"


class BlueIrisCommandUncertain(BlueIrisError):
    """Blue Iris gave no usable reply to a command, so it may or may not have been carried out."""

    def __init__(self, key: str, **placeholders: str) -> None:
        """Say which command, by one of the translated messages."""
        self.key = key
        super().__init__(**placeholders)
