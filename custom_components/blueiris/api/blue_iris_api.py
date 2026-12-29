from __future__ import annotations

import asyncio
import hashlib
import logging
import re
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from datetime import UTC, datetime
from functools import partial
from typing import Any
from urllib.parse import quote

import aiohttp
from aiohttp import ClientSession, ClientTimeout
from homeassistant.const import (
    CONF_HOST,
    CONF_PASSWORD,
    CONF_PORT,
    CONF_SSL,
    CONF_USERNAME,
    CONF_VERIFY_SSL,
)
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.aiohttp_client import async_create_clientsession

from ..errors import (
    BlueIrisAuthError,
    BlueIrisClosedError,
    BlueIrisCommandUncertain,
    BlueIrisConnectionError,
    BlueIrisNoImageError,
    BlueIrisRedirectError,
    BlueIrisRefusedError,
    BlueIrisResponseError,
    BlueIrisServerError,
    translated,
)
from ..helpers.const import (
    AI_CATEGORIES,
    ALL_CAMERAS_ID,
    BI_ATTR_AUDIO,
    BI_ATTR_GROUP,
    BI_ATTR_ID,
    BI_ATTR_IS_ENABLED,
    BI_ATTR_IS_ONLINE,
    BI_ATTR_NAME,
    BI_ATTR_NEW_VERSION,
    BI_ATTR_PTZ,
    BI_ATTR_SYSTEM_NAME,
    BI_ATTR_TYPE,
    BI_CAMERA_TYPE_GENERIC,
    BI_CAMERA_TYPE_GROUP,
    BI_CAMERA_TYPE_SYSTEM,
    CONF_ALLOWED_CAMERA,
    CONF_ALLOWED_PROFILE,
    CONF_ALLOWED_SCHEDULE,
    CONF_HOLD_PROFILE_CHANGES,
    CONF_STREAM_TYPE,
    CONF_SUPPORT_STREAM,
    DEFAULT_HOLD_PROFILE_CHANGES,
    DEFAULT_PORT,
    DEFAULT_STREAM_TYPE,
    DOMAIN,
    SENSOR_OPTIONS,
)
from ..helpers.entity import normalize_label_list
from ..models.camera_data import CameraData
from ..models.ids import CameraId, ProfileNumber, ScheduleName

_LOGGER = logging.getLogger(__name__)

DEFAULT_TIMEOUT = ClientTimeout(total=10)
# A read is tried twice in all (one retry, here only), so with the 10 s timeout one failing read ends within about 21 s.
# Commands are never retried (_post_command).
MAX_RETRIES = 2
RETRY_DELAY = 1  # seconds
ALERTLIST_LOOKBACK_SECONDS = 24 * 60 * 60
ALERTLIST_CLOCK_SKEW_SECONDS = 5 * 60
# Status `lock`: the schedule runs, the profile is held, or it is set temporarily. Blue Iris sends it as text.
SCHEDULE_RUNS = 0
PROFILE_HELD = 1
PROFILE_TEMPORARY = 2
# Status `signal`: Blue Iris's global Shield, off (red, "Disarmed"), on (green, armed) or arming (yellow: a timed move
# from off to on). Blue Iris sends it as text.
SHIELD_OFF = 0
SHIELD_ON = 1
SHIELD_ARMING = 2
# The longest uptime taken as real (a hundred years): anything longer is not an uptime.
_MAX_UPTIME_SECONDS = 100 * 366 * 86400


def _refusal_reason(reply: dict[str, Any]) -> str:
    """The reason Blue Iris gives for a refused request: in `data` (reason, error, message) or the top-level `status`."""
    data = reply.get("data")
    if isinstance(data, dict):
        for key in ("reason", "error", "message"):
            if data.get(key):
                return str(data[key])
    status = reply.get("status")
    return status if isinstance(status, str) else ""


def uptime_seconds(value: object) -> int | None:
    """Read Blue Iris's uptime, days:hours:minutes:seconds (the leading fields may be left out), as seconds."""
    if not isinstance(value, str) or not re.fullmatch(r"([0-9]{1,18}:){1,3}[0-9]{1,18}", value.strip()):
        return None
    seconds = 0
    for part, unit in zip(reversed(value.strip().split(":")), (1, 60, 3600, 86400), strict=False):
        seconds += int(part) * unit
    return seconds if seconds <= _MAX_UPTIME_SECONDS else None


def as_int(value: Any) -> int | None:
    """Return a whole number Blue Iris sent as a number or as text, or None for anything else."""
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value
    if isinstance(value, str) and re.fullmatch(r"-?[0-9]{1,18}", value.strip()):
        return int(value.strip())
    return None


def optional_bool(value: Any) -> bool | None:
    """Return a true/false Blue Iris sent as a boolean, a number or text, or None when it sent nothing usable."""
    if isinstance(value, bool):
        return value
    number = as_int(value)
    if number is not None:
        return number != 0
    if isinstance(value, str) and value.strip().lower() in ("true", "false"):
        return value.strip().lower() == "true"
    return None


def _without(value: Any, secrets: tuple[str, ...]) -> Any:
    """Return a reply's value with every secret in its text replaced."""
    if isinstance(value, str):
        for secret in secrets:
            value = value.replace(secret, "<session>")
        return value
    if isinstance(value, dict):
        return {_without(key, secrets): _without(item, secrets) for key, item in value.items()}
    if isinstance(value, list):
        return [_without(item, secrets) for item in value]
    return value


def _readable_login_data(data: dict[str, Any]) -> dict[str, Any]:
    """Return the login data without what can't be read: a list that isn't one, a version that isn't text, a right that
    isn't a flag. A name that can't be read is left empty, so the others keep their numbers.
    """
    kinds: dict[str, type] = {"profiles": list, "schedules": list, "version": str, BI_ATTR_NEW_VERSION: str}
    readable: dict[str, Any] = {k: v for k, v in data.items() if isinstance(v, kinds.get(k, object))}
    for key in ("profiles", "schedules"):
        if key in readable:
            readable[key] = [name if isinstance(name, str) else "" for name in readable[key]]
    if "admin" in readable:
        readable["admin"] = optional_bool(readable["admin"]) is True
    return readable


def holds_profile(status: Mapping[str, Any]) -> bool:
    """Whether nothing will change the active profile by itself: it is held, or Blue Iris has no schedule to run."""
    return as_int(status.get("lock")) == PROFILE_HELD or status.get("schedule") == ""


@dataclass(slots=True)
class BlueIrisConfig:
    """Runtime configuration used by the Blue Iris API client and entity setup."""

    host: str
    port: int
    ssl: bool
    verify_ssl: bool
    username: str
    password: str

    # The options.
    stream_type: str = DEFAULT_STREAM_TYPE
    support_stream: bool = False
    hold_profile_changes: bool = DEFAULT_HOLD_PROFILE_CHANGES
    allowed_camera: list[str] | None = None
    allowed_profile: list[str] | None = None
    allowed_schedule: list[str] | None = None
    # The cameras allowed for each sensor, and the labels of each AI category.
    allowed_sensors: dict[str, list[str] | None] = field(default_factory=dict)
    ai_labels: dict[str, set[str]] = field(default_factory=dict)

    @classmethod
    def from_entry(cls, data: Mapping[str, Any], options: Mapping[str, Any] | None = None) -> BlueIrisConfig:
        """Build the configuration from a config entry's data and options (or a form's input), with defaults."""
        options = options or {}
        return cls(
            host=str(data.get(CONF_HOST, "")).strip(),
            port=int(data.get(CONF_PORT, DEFAULT_PORT)),
            ssl=bool(data.get(CONF_SSL, False)),
            verify_ssl=bool(data.get(CONF_VERIFY_SSL, True)),
            username=str(data.get(CONF_USERNAME, "")),
            password=str(data.get(CONF_PASSWORD, "")),
            stream_type=str(options.get(CONF_STREAM_TYPE, DEFAULT_STREAM_TYPE)),
            support_stream=bool(options.get(CONF_SUPPORT_STREAM, False)),
            hold_profile_changes=bool(options.get(CONF_HOLD_PROFILE_CHANGES, DEFAULT_HOLD_PROFILE_CHANGES)),
            allowed_camera=options.get(CONF_ALLOWED_CAMERA, []),
            allowed_profile=options.get(CONF_ALLOWED_PROFILE, []),
            allowed_schedule=options.get(CONF_ALLOWED_SCHEDULE, []),
            allowed_sensors={sensor: options.get(option, []) for sensor, option in SENSOR_OPTIONS.items()},
            ai_labels={
                sensor: set(normalize_label_list(options.get(category.option)))
                for sensor, category in AI_CATEGORIES.items()
            },
        )


class BlueIrisApi:
    """Handles Blue Iris data retrieval and control."""

    def __init__(
        self, hass: HomeAssistant, config: BlueIrisConfig, on_new_session: Callable[[], None] | None = None
    ) -> None:
        """Initialize the API client, caches, and session-management state."""
        self.hass = hass
        self._config = config
        # Told when a login brought a new session: a running stream must use it.
        self._on_new_session = on_new_session

        self.session: ClientSession | None = None
        self.session_id: str | None = None
        self.is_logged_in: bool = False
        self.system_name: str | None = None

        # Prevent concurrent login/session churn (important with short session timeouts)
        self._login_lock = asyncio.Lock()
        # Set once Blue Iris rejects the credentials; no login is attempted again with them.
        self._credentials_rejected: str | None = None

        # Cached server metadata from login (version, license, etc.)
        self._login_data: dict[str, Any] = {}
        # Cached results from fetchers (used by config flow and as a fallback)
        self._last_status: dict[str, Any] = {}
        self._last_camlist: list[CameraData] = []
        # Counts the command answers stored in _last_status, so a status read that began before one is known as older.
        self._command_answers = 0

        # The latest trigger, and the latest preset, out for each camera, and its send.
        self._latest_command: dict[tuple[CameraId, str], tuple[int, asyncio.Task[None]]] = {}
        # Set when the client is closed: nothing is sent any more.
        self._closed = False

        self.last_status_update: datetime | None = None
        self.last_camlist_update: datetime | None = None

    @staticmethod
    def _version_to_bi_update_value(version: str) -> int:
        """Convert dotted version like '5.3.9.6' to BI's decimal update value.

        BI expects the version as a HEX-formatted number converted to decimal.
        Example:
            5.3.9.6 -> 0x05030906 -> 84084998
        """
        texts = [p.strip() for p in version.split(".")]
        if len(texts) != 4 or not all(re.fullmatch(r"[0-9]{1,3}", t) and int(t) <= 255 for t in texts):
            # Each part is one byte of the value Blue Iris expects; anything else would install the wrong version.
            raise translated(HomeAssistantError, "version_not_installable", version=version)
        return int.from_bytes(int(t) for t in texts)

    @staticmethod
    def _camera_data_from_camlist(c: dict[str, Any]) -> CameraData | None:
        """Read one entry of the camera list; None when it holds no text for an ID."""
        raw_id = c.get(BI_ATTR_ID)
        camera_id = CameraId(raw_id.strip() if isinstance(raw_id, str) else "")
        if not camera_id:
            return None
        # An empty list of members is a camera: Blue Iris's own web interface drops it.
        raw_members = c.get(BI_ATTR_GROUP)
        members = raw_members if isinstance(raw_members, list) else []
        sent_type = as_int(c.get(BI_ATTR_TYPE))
        is_system = camera_id == ALL_CAMERAS_ID or camera_id.startswith("@")
        if is_system:
            camera_type = BI_CAMERA_TYPE_SYSTEM
        elif members:
            camera_type = BI_CAMERA_TYPE_GROUP
        else:
            camera_type = sent_type if sent_type is not None else BI_CAMERA_TYPE_GENERIC
        is_group = camera_type == BI_CAMERA_TYPE_GROUP

        name = str(c.get(BI_ATTR_NAME) or camera_id).lstrip("+").strip()
        # Groups and system views often have no isOnline.
        online = c.get(BI_ATTR_IS_ENABLED if is_group or is_system else BI_ATTR_IS_ONLINE)
        return CameraData(
            data=dict(c),
            id=camera_id,
            name=f"Group: {name}" if is_group else name,
            has_audio=optional_bool(c.get(BI_ATTR_AUDIO)) is True,
            is_online=optional_bool(online) is True,
            group_cameras=[CameraId(m.strip()) for m in members if isinstance(m, str) and m.strip()]
            if is_group
            else None,
            is_system=is_system,
            type=camera_type,
            has_ptz=optional_bool(c.get(BI_ATTR_PTZ)),
        )

    def update_config(self, config: BlueIrisConfig) -> None:
        """Replace the active API configuration with a new config snapshot."""
        self._config = config

    @property
    def config(self) -> BlueIrisConfig:
        """Public integration config (do not mutate)."""
        return self._config

    @property
    def base_url(self) -> str:
        scheme = "https" if self._config.ssl else "http"
        return f"{scheme}://{self._config.host}:{self._config.port}"

    @property
    def url(self) -> str:
        """Return the JSON API endpoint URL for the configured Blue Iris server."""
        return f"{self.base_url}/json"

    def still_image_url(self, camera_id: CameraId) -> str:
        """The current still image of a camera; the session goes with it as a cookie, not in the URL."""
        return f"{self.base_url}/image/{camera_id}"

    # --- Cached compatibility properties (read-only) ---
    @property
    def data(self) -> dict[str, Any]:
        """Return cached login metadata from the most recent successful login."""
        return self._login_data

    @property
    def status(self) -> dict[str, Any]:
        """Return cached server status from the most recent status request."""
        return self._last_status

    @property
    def camera_list(self) -> list[CameraData]:
        """Return the cached normalized camera list from the most recent camlist request."""
        return self._last_camlist

    async def ensure_session(self) -> ClientSession:
        """Return this client's aiohttp session, creating it on first use; a closed client gives none."""
        if self._closed:
            raise BlueIrisClosedError
        if self.session is None or self.session.closed:
            # Home Assistant's session, so proxies and SSL follow its conventions; async_close detaches it. It keeps no
            # cookies: an older session cookie of Blue Iris's would take the place of the one an image is asked with.
            self.session = async_create_clientsession(
                self.hass, auto_cleanup=False, timeout=DEFAULT_TIMEOUT, cookie_jar=aiohttp.DummyCookieJar()
            )
        return self.session

    def _clean(self, reply: dict[str, Any], asked_with: object) -> dict[str, Any]:
        """Return a reply with the sessions it might repeat replaced, except where Blue Iris hands one out."""
        sessions = (asked_with, self.session_id, reply.get("session"))
        secrets = tuple(s for s in sessions if isinstance(s, str) and s)
        return {key: value if key == "session" else _without(value, secrets) for key, value in reply.items()}

    def _ssl_param(self) -> bool:
        """aiohttp's ssl argument: True checks the certificate (its default), False turns the check off."""
        return not (self._config.ssl and not self._config.verify_ssl)

    def _is_auth_failure(self, reason: str) -> bool:
        """Return True when a Blue Iris response reason indicates auth/session failure."""
        r = (reason or "").strip().lower()
        return (
            "invalid session" in r
            or "access denied" in r
            or "unauthorized" in r
            or "authorization" in r
            or "not logged in" in r
            or r == "login"
            or r.startswith("login ")
            or "authentication" in r
            or "not authenticated" in r
        )

    async def _post_with_session(self, payload: dict[str, Any], *, action: str | None) -> dict[str, Any] | None:
        """Post including the current session id; a command (one with an action name) is sent once."""
        payload = dict(payload)
        payload["session"] = self.session_id
        if action is not None:
            return await self._post_command(payload, action)
        return await self.async_post(payload)

    async def _post_command(self, payload: dict[str, Any], action: str) -> dict[str, Any]:
        """POST a command exactly once. Without a usable reply it may or may not have been carried out."""
        _LOGGER.debug("Sending a command to Blue Iris: %s", {k: v for k, v in payload.items() if k != "session"})
        session = await self.ensure_session()
        try:
            async with session.post(self.url, json=payload, ssl=self._ssl_param(), allow_redirects=False) as response:
                if 300 <= response.status < 400:
                    raise BlueIrisRedirectError
                response.raise_for_status()
                result = await response.json(content_type=None)
        except Exception as err:
            _LOGGER.warning("Blue Iris gave no usable reply to cmd=%s: %s", payload.get("cmd"), type(err).__name__)
            raise BlueIrisCommandUncertain("command_not_confirmed", action=action) from err
        if not isinstance(result, dict) or result.get("result") not in ("success", "fail"):
            raise BlueIrisCommandUncertain("command_reply_unreadable", action=action)
        return self._clean(result, payload.get("session"))

    async def async_post(self, payload: dict[str, Any], *, attempts: int = MAX_RETRIES) -> dict[str, Any] | None:
        """POST a read, retried on transport errors; None when no attempt got a reply.

        Raises BlueIrisServerError when the last attempt was answered with an HTTP error.
        """
        error_status: int | None = None
        for attempt in range(1, attempts + 1):
            error_status = None
            session = await self.ensure_session()
            try:
                async with session.post(
                    self.url, json=payload, ssl=self._ssl_param(), allow_redirects=False
                ) as response:
                    if 300 <= response.status < 400:
                        raise BlueIrisRedirectError
                    if response.status >= 400:
                        error_status = response.status
                    response.raise_for_status()
                    try:
                        reply = await response.json(content_type=None)
                    except ValueError:
                        reply = None  # an answer, but not JSON: a proxy's page, say
            except BlueIrisRedirectError:
                raise
            except (aiohttp.ClientError, TimeoutError) as ex:
                # Home Assistant reports a server that can't be used once, through the failed update. Only a failed
                # connection has a text of its own; the others can quote what the server sent.
                detail = f": {ex}" if isinstance(ex, aiohttp.ClientConnectorError) else ""
                if error_status is not None:
                    detail = f": HTTP {error_status}"
                _LOGGER.debug(
                    "Blue Iris request failed (attempt %s/%s): %s%s", attempt, attempts, type(ex).__name__, detail
                )
            except Exception:
                _LOGGER.exception("Unexpected error talking to Blue Iris (attempt %s/%s)", attempt, attempts)
            else:
                # An answer, so not asked again; one that is not a JSON object can't be read.
                if not isinstance(reply, dict):
                    raise BlueIrisResponseError(
                        f"Blue Iris sent a reply to {payload.get('cmd')} the integration could not read (not an object)"
                    )
                return self._clean(reply, payload.get("session"))
            if attempt < attempts:
                await asyncio.sleep(RETRY_DELAY)

        if error_status is not None:
            raise BlueIrisServerError(error_status)
        return None

    async def login(self) -> None:
        """Log into Blue Iris and set session_id."""
        async with self._login_lock:
            # Another coroutine may have logged in while we waited.
            if self.is_logged_in and self.session_id:
                return
            if self._credentials_rejected:
                # Blue Iris rejected these credentials: never send them again (re-authentication replaces the client).
                raise BlueIrisAuthError(self._credentials_rejected)

            resp = await self.async_post({"cmd": "login"})
            if resp is None:
                raise BlueIrisConnectionError("Blue Iris could not be reached to log in")
            session = resp.get("session")
            if resp.get("result") != "fail" or not isinstance(session, str) or not session:
                raise BlueIrisResponseError("Blue Iris sent a login challenge the integration could not read")

            user = self._config.username or ""
            pwd = self._config.password or ""

            # Blue Iris's login asks for MD5.
            token = hashlib.md5(f"{user}:{session}:{pwd}".encode()).hexdigest()  # noqa: S324

            # The challenge is used up by this request, so it is sent once; a failure restarts the login at step 1.
            resp2 = await self.async_post({"cmd": "login", "session": session, "response": token}, attempts=1)
            if resp2 is None:
                raise BlueIrisConnectionError("Blue Iris could not be reached to log in")
            data = resp2.get("data")
            reason = data.get("reason") if isinstance(data, dict) else None
            if resp2.get("result") == "fail" and not reason and resp2.get("session"):
                # A new challenge, not a refusal (e.g. a replayed or expired one): the login did not complete.
                raise BlueIrisResponseError("Blue Iris did not complete the login; it is tried again at the next poll")
            if resp2.get("result") == "fail":
                # Blue Iris answered the login and refused it: the username or password is not accepted.
                self._credentials_rejected = (
                    f"Blue Iris rejected the username or password (login verification failed: {reason!r})"
                )
                raise BlueIrisAuthError(self._credentials_rejected)
            new_session = resp2.get("session", session)
            if (
                resp2.get("result") != "success"
                or not isinstance(new_session, str)
                or not new_session
                or not isinstance(data, dict)
            ):
                raise BlueIrisResponseError("Blue Iris sent a login reply the integration could not read")
            if self._closed:
                raise BlueIrisClosedError

            self.session_id = new_session
            self.is_logged_in = True
            # A list that can't be read now keeps its last value, as in the re-read below.
            last_lists = {key: value for key, value in self._login_data.items() if key in ("profiles", "schedules")}
            self._store_login_data({**last_lists, **_readable_login_data(data)})
            if self._on_new_session is not None:
                self._on_new_session()

    def _forget_session(self, refused: str | None) -> None:
        """Drop the session Blue Iris refused, unless another request has already renewed it."""
        if self.session_id == refused:
            self.is_logged_in = False
            self.session_id = None

    def _store_login_data(self, data: dict[str, Any]) -> None:
        """Keep the login data (versions, permissions, lists) and the system name it carries."""
        self._login_data = data
        system_name = self._login_data.get(BI_ATTR_SYSTEM_NAME)
        self.system_name = system_name.strip() if isinstance(system_name, str) else None

    async def refresh_login_data(self) -> None:
        """Re-read the login data (the installed and newest versions) on the current session.

        A login request carrying the session and no response answers with the login data and no new session. When
        Blue Iris refuses that, a full login takes its place; when it doesn't answer, nothing more is sent.
        """
        used = self.session_id
        if self.is_logged_in and used:
            reply = await self.async_post({"cmd": "login", "session": used})
            if reply is None:
                raise BlueIrisConnectionError("Blue Iris did not answer the re-read of its login data")
            if reply.get("result") == "success" and isinstance(reply.get("data"), dict):
                # Merged: a field the reply leaves out keeps its value from the last full login, except the newer
                # version, which Blue Iris sends only while there is one.
                kept = {k: v for k, v in self._login_data.items() if k != BI_ATTR_NEW_VERSION}
                self._store_login_data({**kept, **_readable_login_data(reply["data"])})
                return
            if reply.get("result") != "fail":
                raise BlueIrisResponseError("Blue Iris sent login data the integration could not read")
            _LOGGER.debug("Blue Iris refused to re-read the login data on the session; logging in again")
        self._forget_session(used)
        await self.login()

    async def verified_post(self, payload: dict[str, Any], *, action: str | None = None) -> dict[str, Any]:
        """POST a read or a command, logging in again and resending once when Blue Iris refused the session.

        A command (a call with an action name, used in messages) is sent once per attempt and never resent after a lost reply (it raises BlueIrisCommandUncertain).
        Blue Iris refusing the session means it did not carry the command out, so that one case is sent again.
        """
        payload = dict(payload)

        if not self.is_logged_in or not self.session_id:
            _LOGGER.debug("Not logged in; logging in")
            await self.login()

        used = self.session_id
        result = await self._post_with_session(payload, action=action)
        if result is None:
            _LOGGER.debug("Blue Iris cmd=%s no response", payload.get("cmd"))
            raise BlueIrisConnectionError(f"Blue Iris gave no reply to {payload.get('cmd')}")

        cmd = payload.get("cmd")
        res = result.get("result")
        _LOGGER.debug(
            "Blue Iris cmd=%s result=%s has_session=%s",
            cmd,
            res,
            self.session_id is not None,
        )

        if res not in ("success", "fail"):
            raise BlueIrisResponseError(f"Blue Iris sent a reply to {cmd} the integration could not read (no result)")
        if res != "fail":
            return result

        raw_reason = _refusal_reason(result)
        reason_l = str(raw_reason).lower()

        _LOGGER.debug(
            "Blue Iris cmd=%s returned fail. reason=%r has_session=%s",
            cmd,
            raw_reason,
            self.session_id is not None,
        )

        challenge = not reason_l and bool(result.get("session"))
        auth_fail = self._is_auth_failure(reason_l) or challenge
        if not auth_fail:
            raise BlueIrisRefusedError(cmd, raw_reason)

        _LOGGER.debug("Auth failure (%s). Re-authenticating and retrying once.", raw_reason)

        self._forget_session(used)
        await self.login()

        result = await self._post_with_session(payload, action=action)
        if result is None:
            raise BlueIrisConnectionError(f"Blue Iris gave no reply to {cmd} after logging in again")

        if result.get("result") not in ("success", "fail"):
            raise BlueIrisResponseError(f"Blue Iris sent a reply to {cmd} the integration could not read (no result)")
        if result.get("result") == "fail":
            raise BlueIrisRefusedError(cmd, _refusal_reason(result))

        return result

    async def fetch_camera_image(self, camera_id: CameraId) -> bytes:
        """Fetch a current still image for a camera, retrying once after re-auth; an error says why there is none."""
        return await self._fetch_image(lambda: self.still_image_url(camera_id), f"camera image {camera_id}")

    @staticmethod
    def _alert_records_from_response(resp: dict[str, Any]) -> list[dict[str, Any]]:
        """Return the alerts of a Blue Iris alertlist response; an empty list when it holds none.

        No `data`, an empty list or an empty object means no alerts. An alert without a date makes the reply unreadable:
        which one is the latest can't be told.
        """
        data = resp.get("data")
        if data in (None, [], {}):
            return []
        if isinstance(data, list) and all(isinstance(a, dict) and as_int(a.get("date")) is not None for a in data):
            return data
        raise BlueIrisResponseError("Blue Iris sent an alert list the integration could not read")

    def alert_image_url(self, alert_ref: str, *, full: bool = True) -> str:
        """Build a Blue Iris alert image URL: the high-resolution JPEG, or the alert's thumbnail."""
        ref = quote(alert_ref.lstrip("/"), safe="@._-/")
        return f"{self.base_url}/alerts/{ref}?fulljpeg" if full else f"{self.base_url}/thumbs/{ref}"

    @staticmethod
    def _alert_images_from_record(record: dict[str, Any]) -> list[tuple[str, bool]]:
        """Return the alert's image references to try, each with whether to ask for the high-resolution JPEG.

        As Blue Iris's own web interface does: the record number from `path`, with the high-resolution JPEG only when
        `filesize` shows one (a size in brackets), otherwise the thumbnail; then the alert's file name.
        """
        images: list[tuple[str, bool]] = []

        path = record.get("path")
        if isinstance(path, str) and path.strip():
            ref = path.strip().replace("\\", "/").lstrip("/")
            if ref.startswith("@"):
                ref = ref.split(".", 1)[0]
            filesize = record.get("filesize")
            images.append((ref, not isinstance(filesize, str) or "(" in filesize))

        file_value = record.get("file")
        if isinstance(file_value, str) and file_value.strip():
            images.append((file_value.strip().replace("\\", "/").lstrip("/"), True))

        return list(dict.fromkeys(images))

    async def fetch_latest_alert_record(
        self,
        camera_id: CameraId,
    ) -> dict[str, Any] | None:
        """Fetch the latest Blue Iris alert record for a camera."""
        now = int(datetime.now(UTC).timestamp())

        resp = await self.verified_post(
            {
                "cmd": "alertlist",
                "camera": camera_id,
                "view": "alerts",
                "startdate": now - ALERTLIST_LOOKBACK_SECONDS,
                "enddate": now + ALERTLIST_CLOCK_SKEW_SECONDS,
            }
        )

        records = self._alert_records_from_response(resp)
        _LOGGER.debug(
            "Blue Iris alertlist for %s returned %s records",
            camera_id,
            len(records),
        )

        if not records:
            _LOGGER.debug(
                "No Blue Iris alert records found for %s in the last %s seconds",
                camera_id,
                ALERTLIST_LOOKBACK_SECONDS,
            )
            return None

        return max(records, key=lambda record: as_int(record.get("date")) or 0)  # the first of two with one date

    async def fetch_alert_image(self, alert_ref: str, *, full: bool = True) -> bytes:
        """Fetch a Blue Iris alert image by alert reference or filename: the high-resolution JPEG or the thumbnail."""
        return await self._fetch_image(lambda: self.alert_image_url(alert_ref, full=full), f"alert image {alert_ref}")

    async def _fetch_image(self, build_url: Callable[[], str], what: str) -> bytes:
        """GET an image with the Blue Iris session as a cookie only; an error says why it cannot be had.

        Logs in first when there is no session, and logs in again once on 401/403. The username and password are
        never sent with an image. Nothing logged or raised here includes the URL or an exception's text (they can hold
        the session).
        """
        if not (self.is_logged_in and self.session_id):
            await self.login()

        for attempt in (0, 1):
            session = await self.ensure_session()
            used = self.session_id
            headers = {"Cookie": f"session={used}"}
            try:
                async with session.get(
                    build_url(), headers=headers, ssl=self._ssl_param(), allow_redirects=False
                ) as resp:
                    status, content_type = resp.status, resp.content_type
                    image = await resp.read() if 200 <= status < 300 and content_type.startswith("image/") else b""
            except (aiohttp.ClientError, TimeoutError) as err:
                raise BlueIrisConnectionError(f"Fetching {what} failed: {type(err).__name__}") from err

            if status in (401, 403) and attempt == 0:
                _LOGGER.debug("Blue Iris refused %s (HTTP %s); logging in again once", what, status)
                self._forget_session(used)
                await self.login()
                continue
            if 300 <= status < 400:
                raise BlueIrisRedirectError
            if status >= 400:
                raise BlueIrisServerError(status)
            break
        if not image:
            # For an alert saved as a video, Blue Iris answers &fulljpeg with the MP4.
            raise BlueIrisNoImageError
        if self._closed:
            raise BlueIrisClosedError  # unloaded meanwhile: a load since then may have fetched a newer one
        return image

    async def fetch_image_of_alert(self, record: dict[str, Any]) -> tuple[bytes, str] | None:
        """Fetch an alert's image, by the first of its references that gives one: the image and that reference.

        None when the alert names no image; an error says why the last reference gave none.
        """
        failure: HomeAssistantError | None = None
        for alert_ref, full in self._alert_images_from_record(record):
            try:
                return await self.fetch_alert_image(alert_ref, full=full), alert_ref
            except HomeAssistantError as err:
                _LOGGER.debug("No image for the alert by %s: %s", alert_ref, err)
                failure = err
        if failure is not None:
            raise failure
        _LOGGER.debug("The latest Blue Iris alert names no image: %s", record)
        return None

    async def fetch_status(self) -> dict[str, Any]:
        """Fetch the current status; when a command was answered meanwhile, that newer answer is the status."""
        answers = self._command_answers
        resp = await self.verified_post({"cmd": "status"})
        status = resp.get("data")
        if not isinstance(status, dict):
            raise BlueIrisResponseError("Blue Iris sent a status reply the integration could not read")
        if self._command_answers != answers:
            return self._last_status
        self._last_status = status
        self.last_status_update = datetime.now(UTC)
        return status

    async def fetch_camlist(self) -> list[CameraData]:
        """Fetch the raw camera list, normalize it, and update the local camera cache."""
        resp = await self.verified_post({"cmd": "camlist"})
        cams = resp.get("data")
        if not isinstance(cams, list):
            raise BlueIrisResponseError("Blue Iris sent a camera list the integration could not read")

        camera_list: list[CameraData] = []
        for c in cams:
            if not isinstance(c, dict):
                continue
            cam = self._camera_data_from_camlist(c)
            if cam:
                camera_list.append(cam)
        if cams and not camera_list:
            raise BlueIrisResponseError("Blue Iris sent a camera list the integration could not read (no camera in it)")

        self._last_camlist = camera_list
        self.last_camlist_update = datetime.now(UTC)
        return camera_list

    async def async_update(self) -> None:
        """Read everything a form shows or checks: logging in reads the profiles and schedules."""
        await self.fetch_status()
        await self.fetch_camlist()

    # ---- Actions ----
    async def _shown(
        self, reply: dict[str, Any], shows: Callable[[Mapping[str, Any]], bool]
    ) -> Mapping[str, Any] | None:
        """Return the status in which Blue Iris shows a change, or None: the command's answer, or one read after it."""
        data = reply.get("data")
        if isinstance(data, dict):
            # An answer says nothing about a field it leaves out.
            self._last_status = {**self._last_status, **data}
            self._command_answers += 1
            if shows(data):
                return data
        try:
            status = await self.fetch_status()
        except HomeAssistantError:
            return None
        if not shows(status):
            return None
        self._command_answers += 1  # a status read still out is older than this one
        return status

    async def set_profile(self, profile_id: ProfileNumber, hold: bool | None = None) -> None:
        """Set the active Blue Iris profile, and hold it when the integration's hold option is on.

        Blue Iris sets another profile temporarily, and holds the profile already active when it is sent (also while
        the schedule runs). So the profile is sent only when what Blue Iris holds now differs from what is asked:
        without hold, nothing is sent when the profile is already active (sending it would hold it); with hold,
        nothing is sent when it is already held.
        """
        if hold is None:
            hold = self._config.hold_profile_changes
        wanted = int(profile_id)
        current = await self.fetch_status()
        active = as_int(current.get("profile"))
        if active is None and not hold:
            raise translated(HomeAssistantError, "profile_state_unknown")
        if active == wanted and (not hold or holds_profile(current)):
            return

        payload = {"cmd": "status", "profile": wanted}
        names = self._login_data.get("profiles") or []
        name = (names[wanted] if wanted < len(names) else "") or str(wanted)  # as the user knows it, for the messages
        reply = await self.verified_post(payload, action=f"change to profile {name}")
        shown = await self._shown(reply, lambda status: as_int(status.get("profile")) == wanted)
        if shown is None:
            raise BlueIrisCommandUncertain("command_not_confirmed", action=f"change to profile {name}")
        if not hold or holds_profile(shown):
            return

        def held(status: Mapping[str, Any]) -> bool:
            return as_int(status.get("profile")) == wanted and holds_profile(status)

        cause: HomeAssistantError | None = None
        try:
            reply = await self.verified_post(payload, action=f"hold of profile {name}")
            if await self._shown(reply, held):
                return
        except BlueIrisRefusedError as err:
            raise translated(HomeAssistantError, "hold_refused", profile=name, reason=err.reason) from err
        except HomeAssistantError as err:
            cause = err
        raise BlueIrisCommandUncertain("hold_not_confirmed", profile=name) from cause

    async def set_shield(self, on: bool) -> None:
        """Turn Blue Iris's global Shield on (armed) or off; done only when Blue Iris shows the new state."""
        value = SHIELD_ON if on else SHIELD_OFF
        reply = await self.verified_post({"cmd": "status", "signal": value}, action="Shield on" if on else "Shield off")
        # Turning it on may answer arming (yellow) when Blue Iris is set to arm after a delay.
        accepted = (SHIELD_ON, SHIELD_ARMING) if on else (SHIELD_OFF,)
        if not await self._shown(reply, lambda status: as_int(status.get("signal")) in accepted):
            raise BlueIrisCommandUncertain("shield_not_confirmed", state="on" if on else "off")

    async def resume_schedule(self) -> bool:
        """Hand profile changes back to Blue Iris's schedule; False when it already runs and nothing was sent.

        Blue Iris toggles between running and holding on profile -1, so it is sent only when Blue Iris shows a held or
        temporary profile now: sent while the schedule runs, it would hold the current profile instead.
        """
        lock = as_int((await self.fetch_status()).get("lock"))
        if lock == SCHEDULE_RUNS:
            return False
        if lock not in (PROFILE_HELD, PROFILE_TEMPORARY):
            raise translated(HomeAssistantError, "schedule_state_unknown")
        reply = await self.verified_post({"cmd": "status", "profile": -1}, action="resume of the schedule")
        if not await self._shown(reply, lambda status: as_int(status.get("lock")) == SCHEDULE_RUNS):
            raise BlueIrisCommandUncertain("resume_not_confirmed")
        return True

    async def set_schedule(self, schedule_name: ScheduleName) -> None:
        """Set the active Blue Iris schedule; done only when Blue Iris shows it."""
        action = f"change to schedule {schedule_name}"
        reply = await self.verified_post({"cmd": "status", "schedule": str(schedule_name)}, action=action)
        if not await self._shown(reply, lambda status: status.get("schedule") == schedule_name):
            raise BlueIrisCommandUncertain("command_not_confirmed", action=action)

    async def _send_or_join(self, camera_id: CameraId, action: str, number: int, payload: dict[str, Any]) -> None:
        """Send a camera command, or share the outcome of the same one when it is the latest of its kind still unanswered.

        The send is a task of its own, so a caller that stops waiting ends neither the command nor the others' wait.
        """
        kind = (camera_id, str(payload["cmd"]))
        latest = self._latest_command.get(kind)
        if latest is not None and latest[0] == number:
            task = latest[1]
        else:
            task = self.hass.async_create_task(
                self._send_camera_command(payload, action), name=f"{DOMAIN}_{kind[1]}_{camera_id}"
            )
            self._latest_command[kind] = (number, task)
            task.add_done_callback(partial(self._camera_command_done, kind))
        try:
            await asyncio.shield(task)
        except asyncio.CancelledError as err:
            if not task.cancelled():
                raise  # this caller stopped waiting; the command goes on
            raise BlueIrisCommandUncertain("command_not_confirmed", action=action) from err

    async def _send_camera_command(self, payload: dict[str, Any], action: str) -> None:
        await self.verified_post(payload, action=action)

    def _camera_command_done(self, kind: tuple[CameraId, str], task: asyncio.Task[None]) -> None:
        """Free the command's slot; the outcome counts as seen also when every caller stopped waiting."""
        latest = self._latest_command.get(kind)
        if latest is not None and latest[1] is task:
            del self._latest_command[kind]
        if not task.cancelled():
            task.exception()

    async def trigger_camera(self, camera_id: CameraId) -> None:
        """Trigger a camera."""
        await self._send_or_join(camera_id, "trigger", 0, {"cmd": "trigger", "camera": camera_id})

    async def move_to_preset(self, camera_id: CameraId, preset: int) -> None:
        """Move a PTZ camera to a preset."""
        await self._send_or_join(
            camera_id,
            f"move to preset {preset}",
            preset,
            {"cmd": "ptz", "camera": camera_id, "button": 100 + preset},
        )

    async def install_update(self, version: str) -> None:
        """Trigger Blue Iris to install the specified update version."""
        version_value = self._version_to_bi_update_value(version)
        await self.verified_post(
            {"cmd": "status", "update": f"{version_value}, 0"}, action=f"install of update {version}"
        )

    async def async_close(self) -> None:
        """Send nothing more, forget the Blue Iris session and let go of the HTTP session."""
        self._closed = True
        self.is_logged_in = False
        self.session_id = None
        if self.session is not None:
            self.session.detach()
            self.session = None
