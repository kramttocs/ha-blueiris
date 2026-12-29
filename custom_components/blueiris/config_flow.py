"""Config flow for Blue Iris."""

from __future__ import annotations

import logging
from collections import Counter
from collections.abc import AsyncIterator, Awaitable, Iterable, Mapping
from contextlib import asynccontextmanager
from typing import Any

from homeassistant import config_entries
from homeassistant.config_entries import ConfigEntry, ConfigEntryState, ConfigFlowResult
from homeassistant.const import (
    CONF_HOST,
    CONF_PASSWORD,
    CONF_PORT,
    CONF_SSL,
    CONF_USERNAME,
    CONF_VERIFY_SSL,
)
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import selector

from .api.blue_iris_api import BlueIrisApi, BlueIrisConfig
from .errors import BlueIrisAuthError, BlueIrisError
from .helpers import issues
from .helpers.const import (
    AI_CATEGORIES,
    AI_LABELS_HELP,
    BI_CAMERA_TYPE_GENERIC,
    BI_CAMERA_TYPE_GROUP,
    BI_CAMERA_TYPE_SYSTEM,
    CAMERA_OPTION_KEYS,
    CONF_ALLOWED_CAMERA,
    CONF_ALLOWED_MOTION_SENSOR,
    CONF_ALLOWED_PROFILE,
    CONF_ALLOWED_SCHEDULE,
    CONF_HOLD_PROFILE_CHANGES,
    CONF_STREAM_TYPE,
    CONF_SUPPORT_STREAM,
    CONF_SYSTEM_NAME,
    DEFAULT_HOLD_PROFILE_CHANGES,
    DEFAULT_NAME,
    DEFAULT_PORT,
    DEFAULT_STREAM_TYPE,
    DOMAIN,
    SENSOR_OPTIONS,
    STREAM_VIDEO,
)
from .helpers.device import server_identifier
from .helpers.entity import (
    can_have,
    normalize_label_list,
    schedule_names,
    schedules_by_position,
    unique_labels,
)
from .helpers.validation import vol
from .models.camera_data import CameraData

_LOGGER = logging.getLogger(__name__)


_TEXT = selector.TextSelector(selector.TextSelectorConfig(type=selector.TextSelectorType.TEXT))
CONNECTION_DEFAULTS = {
    CONF_PORT: DEFAULT_PORT,
    CONF_SSL: False,
    CONF_VERIFY_SSL: True,
    CONF_USERNAME: "",
    CONF_PASSWORD: "",
}
CONNECTION_FIELDS: dict[str, Any] = {
    CONF_HOST: _TEXT,
    CONF_PORT: selector.NumberSelector(
        selector.NumberSelectorConfig(min=1, max=65535, mode=selector.NumberSelectorMode.BOX)
    ),
    CONF_SSL: selector.BooleanSelector(),
    CONF_VERIFY_SSL: selector.BooleanSelector(),
    CONF_USERNAME: _TEXT,
    CONF_PASSWORD: selector.TextSelector(selector.TextSelectorConfig(type=selector.TextSelectorType.PASSWORD)),
}


def _connection_schema(defaults: Mapping[str, Any], fields: Iterable[str] = CONNECTION_FIELDS) -> vol.Schema:
    """The connection's fields: address, SSL and credentials; one without a default is shown empty."""
    schema: dict[Any, Any] = {}
    for field in fields:
        marker = vol.Required if field in (CONF_HOST, CONF_PORT) else vol.Optional
        schema[marker(field, default=defaults.get(field, vol.UNDEFINED))] = CONNECTION_FIELDS[field]
    return vol.Schema(schema)


def _saved_connection(entry: ConfigEntry) -> dict[str, Any]:
    """What a form shows of the saved connection. The password never goes to the browser; left empty, it is kept."""
    saved = {**CONNECTION_DEFAULTS, **entry.data}
    return {key: value for key, value in saved.items() if key in CONNECTION_FIELDS and key != CONF_PASSWORD}


def _connection_data(user_input: Mapping[str, Any], saved: Mapping[str, Any]) -> dict[str, Any]:
    """The connection a form was filled in with; what it left out, and an empty password, stays as saved."""
    given = {**CONNECTION_DEFAULTS, **saved, **user_input}
    data = {field: given[field] for field in CONNECTION_FIELDS}
    return data | {
        CONF_HOST: data[CONF_HOST].strip(),
        CONF_PORT: cv.port(data[CONF_PORT]),
        CONF_PASSWORD: user_input.get(CONF_PASSWORD) or saved.get(CONF_PASSWORD, ""),
    }


def _system_name(entry: ConfigEntry) -> str | None:
    """The Blue Iris system name of the entry's server: as it runs now, else as the last setup stored it."""
    running = entry.runtime_data.api.system_name if entry.state is ConfigEntryState.LOADED else None
    return running or entry.data.get(CONF_SYSTEM_NAME) or None


def _device_system_name(hass: HomeAssistant, entry: ConfigEntry) -> str | None:
    """The system name of an entry set up before it was stored: its server device's name, "<system name> Server".

    A name the user gives the device is kept apart and does not count. A server without a name has the entry's title
    there, so this is no proof that it had one.
    """
    device = dr.async_get(hass).async_get_device_by_identifier(server_identifier(entry.entry_id), entry.entry_id)
    if device is not None and device.name and device.name.endswith(" Server"):
        return device.name.removesuffix(" Server")
    return None


def _address(data: Mapping[str, Any]) -> tuple[str, int | None]:
    return str(data.get(CONF_HOST)).casefold(), data.get(CONF_PORT)


def _unique_id(data: Mapping[str, Any]) -> str:
    return f"{data[CONF_HOST]}:{data[CONF_PORT]}:{int(data[CONF_SSL])}"


NOT_A_CAMERA = (BI_CAMERA_TYPE_GROUP, BI_CAMERA_TYPE_SYSTEM, BI_CAMERA_TYPE_GENERIC)
# The options that choose from a list, in the forms' order.
CHOICES = (CONF_ALLOWED_CAMERA, CONF_ALLOWED_PROFILE, CONF_ALLOWED_SCHEDULE, *SENSOR_OPTIONS.values())
# With the choices the forms offer, the schedules as Blue Iris lists them: a saved position counts the unnamed ones too.
REPORTED_SCHEDULES = "reported_schedules"


async def _attempt[T](work: Awaitable[T], during: str) -> tuple[T | None, str]:
    """What asking Blue Iris for a form gave, or the form's message for why it failed ("" when it worked).

    The log gets the cause, except of refused credentials.
    """
    try:
        return await work, ""
    except BlueIrisAuthError as err:
        return None, err.form_error
    except Exception as err:
        _LOGGER.exception("Failed to connect to Blue Iris during %s", during)
        return None, err.form_error if isinstance(err, BlueIrisError) else BlueIrisError.form_error


def _build_cached_lists(camera_list: list[CameraData], login_data: Mapping[str, Any]) -> dict[str, list[Any]]:
    """What each option can be chosen from, by the option, from Blue Iris's lists; and the schedules as it lists them."""
    profiles, schedules = login_data.get("profiles") or [], login_data.get("schedules") or []
    # Only the ID is unique in Blue Iris: it goes with a name that two cameras have.
    names = Counter(c.name for c in camera_list)
    camera_opts = [
        selector.SelectOptionDict(value=c.id, label=c.name if names[c.name] == 1 else f"{c.name} ({c.id})")
        for c in camera_list
    ]
    # Groups and Blue Iris's own views have no sensors, nor what has no type of a camera's.
    cameras = [c for c in camera_list if c.type not in NOT_A_CAMERA]
    can = {option: {c.id for c in cameras if can_have(c, sensor)} for sensor, option in SENSOR_OPTIONS.items()}

    profile_labels = unique_labels({number: str(name) for number, name in enumerate(profiles)})
    profile_opts = [selector.SelectOptionDict(value=str(n), label=label) for n, label in profile_labels.items()]

    # Schedules are saved by name, the key Blue Iris itself uses (a position changes when schedules are added).
    schedule_opts = [selector.SelectOptionDict(value=str(name), label=str(name)) for name in schedules if name]

    return {
        CONF_ALLOWED_CAMERA: camera_opts,
        **{option: [camera for camera in camera_opts if camera["value"] in ids] for option, ids in can.items()},
        CONF_ALLOWED_PROFILE: profile_opts,
        CONF_ALLOWED_SCHEDULE: schedule_opts,
        REPORTED_SCHEDULES: schedules,
    }


def _build_settings_schema(
    *,
    cached_lists: dict[str, Any],
    defaults: dict[str, Any],
) -> vol.Schema:
    """Build the common settings schema used for setup 'select' and options 'init'.

    AI labels are intentionally excluded; they have their own step(s).
    """
    schema: dict[Any, Any] = {
        vol.Required(CONF_STREAM_TYPE, default=defaults[CONF_STREAM_TYPE]): _dropdown(
            [selector.SelectOptionDict(value=value, label=value) for value in STREAM_VIDEO]
        ),
        vol.Optional(CONF_SUPPORT_STREAM, default=defaults[CONF_SUPPORT_STREAM]): selector.BooleanSelector(),
    }
    for key in CHOICES:
        if key in defaults:
            schema[vol.Optional(key, default=defaults[key])] = _dropdown(cached_lists[key], multiple=True)
    return vol.Schema(schema)


def _dropdown(options: list[Any], *, multiple: bool = False, custom_value: bool = False) -> selector.SelectSelector:
    """A list to choose from."""
    return selector.SelectSelector(
        selector.SelectSelectorConfig(
            options=options,
            multiple=multiple,
            custom_value=custom_value,
            mode=selector.SelectSelectorMode.DROPDOWN,
        )
    )


@asynccontextmanager
async def _read_client(
    hass: HomeAssistant, data: Mapping[str, Any], options: Mapping[str, Any] | None = None
) -> AsyncIterator[BlueIrisApi]:
    """A client for a form, closed afterwards, that has logged in and read the status and the camera list."""
    api = BlueIrisApi(hass, BlueIrisConfig.from_entry(data, options))
    try:
        await api.async_update()
        yield api
    finally:
        await api.async_close()


async def _async_read_lists(
    hass: HomeAssistant, data: Mapping[str, Any], options: Mapping[str, Any] | None = None
) -> dict[str, list[Any]]:
    """Read the camera, profile and schedule lists from Blue Iris for the forms."""
    async with _read_client(hass, data, options) as api:
        return _build_cached_lists(api.camera_list, api.data)


async def _async_validate_connection(
    hass: HomeAssistant, data: Mapping[str, Any], options: Mapping[str, Any] | None = None
) -> str | None:
    """Validate Blue Iris connection details; return the server's system name."""
    async with _read_client(hass, data, options) as api:
        return api.system_name


def _ai_label_schema(saved: Mapping[str, Any]) -> vol.Schema:
    """The label mapping form, with the labels saved so far (an emptied list stays empty) or the usual ones."""
    return vol.Schema(
        {
            vol.Optional(category.option, default=saved.get(category.option, category.usual_labels)): _dropdown(
                [], multiple=True, custom_value=True
            )
            for category in AI_CATEGORIES.values()
        }
    )


def _ai_labels_from(user_input: Mapping[str, Any]) -> dict[str, list[str]]:
    """The label mapping form's answer, as it is saved."""
    return {c.option: normalize_label_list(user_input.get(c.option) or []) for c in AI_CATEGORIES.values()}


class BlueIrisConfigFlow(config_entries.ConfigFlow, domain=DOMAIN):
    """Handle a config flow for Blue Iris."""

    VERSION = 1
    # 2: the allowed schedules are saved by name, not by position (converted at the next connection, __init__.py).
    MINOR_VERSION = 2

    def __init__(self) -> None:
        self._data: dict[str, Any] = {}
        self._cached_lists: dict[str, list[selector.SelectOptionDict]] = {}
        self._pending_options: dict[str, Any] = {}

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: ConfigEntry) -> config_entries.OptionsFlow:
        return BlueIrisOptionsFlow()

    async def async_step_user(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """First step: connection/auth details."""
        errors: dict[str, str] = {}

        if user_input is not None:
            self._data = _connection_data(user_input, {})
            await self.async_set_unique_id(_unique_id(self._data))
            self._abort_if_unique_id_configured()
            lists, error = await _attempt(_async_read_lists(self.hass, self._data), "config flow")
            if not error:
                self._cached_lists = lists or {}
                return await self.async_step_select()
            errors["base"] = error

        # After an error the form keeps what was typed.
        schema = self.add_suggested_values_to_schema(_connection_schema(CONNECTION_DEFAULTS), user_input)
        return self.async_show_form(step_id="user", data_schema=schema, errors=errors)

    async def async_step_reconfigure(
        self,
        user_input: dict[str, Any] | None = None,
    ) -> ConfigFlowResult:
        """Change the address, SSL settings or credentials; the entry reloads with them."""
        entry = self._get_reconfigure_entry()
        errors: dict[str, str] = {}

        if user_input is not None:
            changes = _connection_data(user_input, entry.data)
            new_data = {**entry.data, **changes}
            if (
                new_data == entry.data
                and entry.state is ConfigEntryState.LOADED
                and entry.runtime_data.last_update_success
            ):
                # Nothing to change and nothing to restart.
                return self.async_abort(reason="reconfigure_successful")
            new_unique_id = _unique_id(new_data)
            if new_unique_id != entry.unique_id:
                # Another entry for that address: refuse before contacting it.
                await self.async_set_unique_id(new_unique_id)
                self._abort_if_unique_id_configured()

            system_name, error = await _attempt(
                _async_validate_connection(self.hass, new_data, entry.options), "reconfigure"
            )
            if error:
                errors["base"] = error
            else:
                # The same address is the same server, whatever it is called now.
                moved = _address(new_data) != _address(entry.data)
                known = _system_name(entry)
                expected = known or _device_system_name(self.hass, entry)
                if moved and known and not system_name:
                    errors["base"] = "server_unnamed"
                elif moved and expected and system_name and system_name.casefold() != expected.casefold():
                    # Its cameras, profiles and schedules would not be the ones this entry was set up with.
                    errors["base"] = "different_server"
                else:
                    return self.async_update_reload_and_abort(entry, unique_id=new_unique_id, data_updates=changes)

        return self.async_show_form(
            step_id="reconfigure",
            data_schema=self.add_suggested_values_to_schema(_connection_schema(_saved_connection(entry)), user_input),
            errors=errors,
        )

    async def async_step_reauth(self, entry_data: Mapping[str, Any]) -> ConfigFlowResult:
        """Blue Iris rejected the stored username or password: ask for new ones."""
        return await self.async_step_reauth_confirm()

    async def async_step_reauth_confirm(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Check new credentials against Blue Iris, then store them and reload the entry."""
        entry = self._get_reauth_entry()
        errors: dict[str, str] = {}

        if user_input is not None:
            changes = {
                CONF_USERNAME: str(user_input.get(CONF_USERNAME, "")),
                CONF_PASSWORD: str(user_input.get(CONF_PASSWORD, "")),
            }
            _, error = await _attempt(
                _async_validate_connection(self.hass, {**entry.data, **changes}, entry.options), "re-authentication"
            )
            if not error:
                return self.async_update_reload_and_abort(entry, data_updates=changes)
            errors["base"] = error

        schema = _connection_schema(_saved_connection(entry), (CONF_USERNAME, CONF_PASSWORD))
        return self.async_show_form(
            step_id="reauth_confirm",
            data_schema=self.add_suggested_values_to_schema(schema, user_input),
            errors=errors,
            description_placeholders={"title": entry.title},
        )

    async def async_step_select(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Second step: general selectors during initial setup (no AI label mapping here)."""
        if user_input is not None:
            self._pending_options = {CONF_HOLD_PROFILE_CHANGES: DEFAULT_HOLD_PROFILE_CHANGES, **user_input}
            if self._pending_options.get(CONF_ALLOWED_MOTION_SENSOR):
                return await self.async_step_ai_labels_setup()
            if not any(self._pending_options.get(key) for key in CAMERA_OPTION_KEYS):
                return await self.async_step_server_only()
            return self._create()

        defaults = {CONF_STREAM_TYPE: DEFAULT_STREAM_TYPE, CONF_SUPPORT_STREAM: False, **{key: [] for key in CHOICES}}
        schema = _build_settings_schema(cached_lists=self._cached_lists, defaults=defaults)
        return self.async_show_form(step_id="select", data_schema=schema, errors={})

    async def async_step_server_only(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Confirm an intentionally server-only configuration."""
        if user_input is not None:
            return self._create()
        return self.async_show_form(step_id="server_only", data_schema=vol.Schema({}))

    async def async_step_ai_labels_setup(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Setup-time AI Label Mapping (shown only when motion sensors selected)."""
        if user_input is not None:
            self._pending_options.update(_ai_labels_from(user_input))
            return self._create()
        return self.async_show_form(
            step_id="ai_labels_setup",
            data_schema=_ai_label_schema(self._pending_options),
            errors={},
            description_placeholders={"help": AI_LABELS_HELP},
        )

    def _create(self) -> ConfigFlowResult:
        """Create the entry; its first load names it after the server."""
        return self.async_create_entry(title=DEFAULT_NAME, data=self._data, options=self._pending_options)


class BlueIrisOptionsFlow(config_entries.OptionsFlowWithReload):
    """Options flow for Blue Iris (2-step).

    Step 1 (init): General settings (cameras/sensors/etc.)
    Step 2 (ai_labels): AI Label Mapping (only if motion sensors enabled)
    """

    def __init__(self) -> None:
        self._cached_lists: dict[str, list[selector.SelectOptionDict]] = {}
        self._pending: dict[str, Any] = {}

    def _offered(self, key: str) -> set[str]:
        """The values the form offers for one of the lists of choices."""
        return {option["value"] for option in self._cached_lists.get(key, [])}

    def _save(self, shown: dict[str, Any]) -> ConfigFlowResult:
        """Save what the forms showed over the options as they are now, so nothing else changes.

        A saved choice Blue Iris doesn't list now (a camera missing from a short list, for example) was not shown, so it
        is kept.
        """
        entry = self.config_entry
        by_position = schedules_by_position(entry)  # names replace them all
        for key in CHOICES:
            if key in shown and not (key == CONF_ALLOWED_SCHEDULE and by_position):
                offered = self._offered(key)
                shown[key] = [*shown[key], *(v for v in entry.options.get(key) or [] if v not in offered)]
        if CONF_ALLOWED_SCHEDULE in shown:
            # The user has now chosen the schedules by name, so nothing is left to convert or review.
            issues.clear(self.hass, entry, issues.SCHEDULES)
            if by_position:
                self.hass.config_entries.async_update_entry(entry, minor_version=2)
        return self.async_create_entry(title="", data={**entry.options, **shown})

    async def async_step_init(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """General settings."""
        if user_input is not None:
            self._pending = dict(user_input)
            if self._pending.get(CONF_ALLOWED_MOTION_SENSOR):
                return await self.async_step_ai_labels()
            return self._save(self._pending)

        # Prefer the running coordinator's last successful snapshot so opening Options
        # does not cause an extra BI login/fetch cycle. Fall back to a fresh API call
        # only if the coordinator is unavailable or has not updated yet.
        entry = self.config_entry
        coordinator = entry.runtime_data if entry.state is ConfigEntryState.LOADED else None

        if coordinator is not None and coordinator.data is not None:
            self._cached_lists = _build_cached_lists(list(coordinator.data.cameras.values()), coordinator.data.data)
        else:
            lists, error = await _attempt(_async_read_lists(self.hass, entry.data, entry.options), "options flow")
            if error:
                return self.async_abort(reason=error)
            self._cached_lists = lists or {}

        choices = {
            key: [value for value in entry.options.get(key) or [] if value in self._offered(key)] for key in CHOICES
        }
        if schedules_by_position(entry):
            reported = self._cached_lists[REPORTED_SCHEDULES]
            converted = schedule_names(entry.options.get(CONF_ALLOWED_SCHEDULE) or [], reported)
            if converted is None or converted[1]:
                del choices[CONF_ALLOWED_SCHEDULE]  # not shown: the saved positions stay until setup converts them all
            else:
                choices[CONF_ALLOWED_SCHEDULE] = converted[0]

        schema = _build_settings_schema(
            cached_lists=self._cached_lists,
            defaults={
                CONF_STREAM_TYPE: entry.options.get(CONF_STREAM_TYPE, DEFAULT_STREAM_TYPE),
                CONF_SUPPORT_STREAM: bool(entry.options.get(CONF_SUPPORT_STREAM, False)),
                **choices,
            },
        )
        return self.async_show_form(step_id="init", data_schema=schema)

    async def async_step_ai_labels(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """AI Label Mapping options (shown only when motion sensors enabled)."""
        if user_input is not None:
            return self._save(self._pending | _ai_labels_from(user_input))

        return self.async_show_form(
            step_id="ai_labels",
            data_schema=_ai_label_schema(self.config_entry.options),
            description_placeholders={"help": AI_LABELS_HELP},
        )
