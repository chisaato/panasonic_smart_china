"""Select entities for Panasonic Smart China wind-direction control.

Each supported AC device gets one select entity per wind-direction axis
declared by its profile (e.g. 上下风向 / 左右风向). Writes go through the
same read-modify-write payload used by the climate platform, so setting a
direction never discards the rest of the device's live state.
"""

from __future__ import annotations

import logging
import time
from datetime import timedelta

from homeassistant.components.select import SelectEntity
from homeassistant.exceptions import ConfigEntryAuthFailed
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.event import async_track_time_interval

from .api import PanasonicApiAuthError, PanasonicApiClient, PanasonicApiError
from .locks import get_device_write_lock
from .const import (
    CONF_CATEGORY,
    CONF_CONTROLLER_MODEL,
    CONF_DEVICE_ID,
    CONF_DEVICE_MODEL,
    CONF_DEVICE_NAME,
    CONF_DEVICES,
    CONF_ENABLED,
    CONF_PROFILE_ID,
    CONF_SSID,
    CONF_TOKEN,
    CONF_USR_ID,
    DOMAIN,
)
from .models import PLATFORM_SELECT, PanasonicWindDirection
from .profiles import find_profile_for_device_config

_LOGGER = logging.getLogger(__name__)

POLLING_INTERVAL = timedelta(seconds=15)
# The cloud status endpoint lags a successful write by about a second. A poll
# landing inside that window would read the old value and roll the entity's
# displayed option back to what it was before the user's command.
POLL_SUPPRESS_AFTER_WRITE = 5.0


def _as_int(value, default=None):
    """Best-effort int conversion for Panasonic status fields."""
    if value is None:
        return default
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


async def async_setup_entry(hass, entry, async_add_entities):
    """Create wind-direction select entities for enabled devices."""
    runtime = hass.data.get(DOMAIN, {}).get(entry.entry_id, {})
    client = runtime.get("client") or PanasonicApiClient(hass, entry.data.get(CONF_SSID))
    account_device_id = runtime.get("account_device_id")
    devices = entry.data.get(CONF_DEVICES, {})

    entities = []
    for device_id, device_config in devices.items():
        if not device_config.get(CONF_ENABLED, True):
            continue

        profile = find_profile_for_device_config(
            profile_id=device_config.get(CONF_PROFILE_ID),
            controller_model=device_config.get(CONF_CONTROLLER_MODEL),
            category_id=device_config.get(CONF_CATEGORY),
        )
        if not profile or PLATFORM_SELECT not in profile.ha_platforms:
            continue
        if not profile.wind_directions:
            continue

        entity_config = {
            **entry.data,
            **device_config,
            CONF_DEVICE_ID: device_id,
        }
        device_name = device_config.get(CONF_DEVICE_NAME, device_id)
        for direction in profile.wind_directions:
            entities.append(
                PanasonicWindDirectionSelect(
                    hass,
                    entry,
                    entity_config,
                    device_name,
                    profile,
                    client,
                    account_device_id,
                    direction,
                )
            )

    async_add_entities(entities, update_before_add=True)


class PanasonicWindDirectionSelect(SelectEntity):
    """A single wind-direction axis exposed as a HA select entity."""

    def __init__(
        self,
        hass,
        entry,
        config,
        device_name,
        profile,
        client,
        account_device_id,
        direction: PanasonicWindDirection,
    ):
        self._hass = hass
        self._entry = entry
        self._usr_id = config[CONF_USR_ID]
        self._device_id = config[CONF_DEVICE_ID]
        self._token = config[CONF_TOKEN]
        self._model = config.get(CONF_DEVICE_MODEL) or config.get(CONF_CONTROLLER_MODEL)
        self._api = client
        self._account_device_id = account_device_id
        self._profile = profile
        self._device_name = device_name
        self._direction = direction
        self._field = direction.field
        self._option_to_value = dict(direction.options)
        self._value_to_option = {v: k for k, v in direction.options.items()}

        self._attr_name = f"{device_name} {direction.name}"
        self._attr_unique_id = f"panasonic_smart_china_{self._device_id}_{self._field}"

        self._available = False
        self._current_option = None
        self._unsub_polling = None
        self._last_write_at = 0.0

    @property
    def should_poll(self):
        return False

    @property
    def available(self):
        return self._available

    @property
    def extra_state_attributes(self) -> dict[str, str]:
        """提供前端匹配设备及风向轴所需的属性。"""
        return {
            **(super().extra_state_attributes or {}),
            "device_id": self._device_id,
            "field": self._field,
        }

    @property
    def device_info(self):
        info = DeviceInfo(
            identifiers={(DOMAIN, self._device_id)},
            name=self._device_name,
            manufacturer="Panasonic",
            model=self._model,
        )
        if self._account_device_id:
            info["via_device_id"] = self._account_device_id
        return info

    @property
    def options(self):
        return list(self._option_to_value.keys())

    @property
    def current_option(self):
        return self._current_option

    async def async_added_to_hass(self):
        await super().async_added_to_hass()
        self._unsub_polling = async_track_time_interval(
            self._hass, self._async_update_interval_wrapper, POLLING_INTERVAL
        )

    async def async_will_remove_from_hass(self):
        if self._unsub_polling:
            self._unsub_polling()
            self._unsub_polling = None
        await super().async_will_remove_from_hass()

    async def _async_update_interval_wrapper(self, now):
        await self.async_update()
        self.async_write_ha_state()

    async def async_update(self):
        try:
            res = await self._api.get_device_status(
                self._profile, self._usr_id, self._device_id, self._token
            )
        except PanasonicApiAuthError as err:
            self._available = False
            raise ConfigEntryAuthFailed("Panasonic Smart China session expired") from err
        except PanasonicApiError as err:
            self._available = False
            _LOGGER.debug("Fetch status failed for %s: %s", self._device_id, err)
            return

        self._available = True
        if time.monotonic() - self._last_write_at < POLL_SUPPRESS_AFTER_WRITE:
            # Keep the locally applied option; the cloud read would be stale.
            return
        self._current_option = self._value_to_option.get(_as_int(res.get(self._field)))

    async def async_select_option(self, option: str):
        value = self._option_to_value.get(option)
        if value is None:
            _LOGGER.warning(
                "Unsupported %s option %s for %s", self._field, option, self._device_id
            )
            return
        await self._send_command({self._field: value})
        self._current_option = option
        self.async_write_ha_state()

    async def _send_command(self, changes):
        """Read-modify-write so other live fields are preserved.

        Use the same per-device lock as the climate platform: concurrent
        commands from two select entities must not echo each other's stale
        field values back to the cloud.
        """
        async with get_device_write_lock(self._device_id):
            latest = await self._fetch_status()
            if latest is None:
                return
            params = self._profile.build_set_payload(changes, latest)
            try:
                await self._api.set_device_status(
                    self._profile, self._usr_id, self._device_id, self._token, params
                )
            except PanasonicApiAuthError as err:
                self._available = False
                raise ConfigEntryAuthFailed("Panasonic Smart China session expired") from err
            except PanasonicApiError as err:
                _LOGGER.error("Set failed for %s: %s", self._device_id, err)
                return
        self._available = True
        self._last_write_at = time.monotonic()

    async def _fetch_status(self):
        try:
            return await self._api.get_device_status(
                self._profile, self._usr_id, self._device_id, self._token
            )
        except PanasonicApiAuthError as err:
            self._available = False
            raise ConfigEntryAuthFailed("Panasonic Smart China session expired") from err
        except PanasonicApiError as err:
            _LOGGER.error("Could not fetch latest status for %s: %s", self._device_id, err)
            return None
