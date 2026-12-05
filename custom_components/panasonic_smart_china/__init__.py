import logging
import math
from pathlib import Path

import voluptuous as vol

from homeassistant.components.climate.const import HVACMode
from homeassistant.components.http import StaticPathConfig
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, ServiceCall
from homeassistant.exceptions import (
    ConfigEntryAuthFailed,
    HomeAssistantError,
    ServiceValidationError,
)
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import config_validation as cv

from .api import PanasonicApiAuthError, PanasonicApiClient, PanasonicApiError
from .const import (
    CONF_CATEGORY,
    CONF_CONTROLLER_MODEL,
    CONF_DEVICE_MODEL,
    CONF_DEVICES,
    CONF_ENTITY_KIND,
    CONF_HA_PLATFORMS,
    CONF_PROFILE_ID,
    CONF_SSID,
    CONF_TOKEN,
    CONF_USR_ID,
    DOMAIN,
    SERVICE_APPLY_PRESET,
)
from .locks import get_device_write_lock
from .models import PanasonicProfile
from .profiles import (
    find_profile_for_device_config,
    find_profiles_for_device,
    supported_platforms,
)

_LOGGER = logging.getLogger(__name__)

PLATFORMS = list(supported_platforms())


def _finite_temperature(value: float) -> float:
    """拒绝无法转换成设备温度整数的非有限值。"""
    if not math.isfinite(value):
        raise vol.Invalid("Temperature must be finite")
    return value


APPLY_PRESET_SCHEMA = vol.Schema(
    {
        vol.Required("device_id"): cv.string,
        vol.Optional("portrait_wind"): cv.string,
        vol.Optional("orientation_wind"): cv.string,
        vol.Optional("wind_set"): cv.string,
        vol.Optional("hvac_mode"): vol.In([mode.value for mode in HVACMode]),
        vol.Optional("target_temperature"): vol.All(
            vol.Coerce(float), _finite_temperature
        ),
        vol.Optional("turn_on"): cv.boolean,
    }
)


def _build_preset_changes(
    data: dict, profile: PanasonicProfile
) -> dict[str, int]:
    """将批量设置中的友好选项转换成设备协议字段。"""
    changes = {}
    for parameter, field in (
        ("portrait_wind", "portraitWindSet"),
        ("orientation_wind", "orientationWindSet"),
    ):
        if parameter not in data:
            continue
        direction = next(
            (item for item in profile.wind_directions if item.field == field), None
        )
        if direction is None or data[parameter] not in direction.options:
            raise ServiceValidationError(f"Unsupported {parameter}: {data[parameter]}")
        changes[field] = direction.options[data[parameter]]

    if "wind_set" in data:
        label = data["wind_set"]
        if label not in profile.fan_mapping:
            raise ServiceValidationError(f"Unsupported wind_set: {label}")
        changes["windSet"] = profile.fan_mapping[label]

    if "hvac_mode" in data:
        mode = HVACMode(data["hvac_mode"])
        if mode == HVACMode.OFF:
            changes["runStatus"] = profile.status_off_value
        elif mode in profile.hvac_mapping:
            changes["runMode"] = profile.hvac_mapping[mode]
        else:
            raise ServiceValidationError(f"Unsupported hvac_mode: {mode}")

    if "target_temperature" in data:
        changes["setTemperature"] = round(data["target_temperature"] * profile.temp_scale)
    # 显式电源参数优先于 hvac_mode=off，其余未指定字段保持当前状态。
    if "turn_on" in data:
        changes["runStatus"] = (
            profile.status_on_value if data["turn_on"] else profile.status_off_value
        )
    return changes


async def _async_apply_preset(hass: HomeAssistant, call: ServiceCall) -> None:
    """在共享设备锁内读取当前状态、合并设置并一次提交。"""
    device_id = call.data["device_id"]
    for entry_id, runtime in hass.data[DOMAIN].items():
        entry = hass.config_entries.async_get_entry(entry_id)
        if entry is None:
            continue
        device_config = entry.data.get(CONF_DEVICES, {}).get(device_id)
        if device_config is None:
            continue
        profile = find_profile_for_device_config(
            profile_id=device_config.get(CONF_PROFILE_ID),
            controller_model=device_config.get(CONF_CONTROLLER_MODEL),
            category_id=device_config.get(CONF_CATEGORY),
        )
        if profile is None:
            raise ServiceValidationError("Device profile not found")
        config = {**entry.data, **device_config}
        client = runtime["client"]
        usr_id = config[CONF_USR_ID]
        token = config[CONF_TOKEN]
        try:
            async with get_device_write_lock(device_id):
                current = await client.get_device_status(profile, usr_id, device_id, token)
                changes = _build_preset_changes(call.data, profile)
                params = profile.build_set_payload(changes, current)
                await client.set_device_status(profile, usr_id, device_id, token, params)
        except PanasonicApiAuthError as err:
            raise ConfigEntryAuthFailed("Panasonic Smart China session expired") from err
        except PanasonicApiError as err:
            raise HomeAssistantError(str(err)) from err
        return
    raise ServiceValidationError(f"Device not found: {device_id}")


def _async_create_account_device(
    hass: HomeAssistant, entry: ConfigEntry
) -> str | None:
    """Create the account service device and return its registry id."""
    account_id = entry.unique_id or entry.data.get(CONF_USR_ID)
    if not account_id:
        _LOGGER.warning("No account id available; account device was not created")
        return None

    account_device = dr.async_get(hass).async_get_or_create(
        config_entry_id=entry.entry_id,
        identifiers={(DOMAIN, str(account_id))},
        name=entry.title,
        manufacturer="Panasonic",
        model="Smart China",
        entry_type=dr.DeviceEntryType.SERVICE,
    )
    return account_device.id


async def async_migrate_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Re-match existing devices so newer AC models get the right profile."""
    if entry.version < 3:
        devices = entry.data.get(CONF_DEVICES, {})
        new_devices = {}
        changed = False
        for device_id, device_config in devices.items():
            updated = dict(device_config)
            model_values = set()
            for key in (CONF_DEVICE_MODEL, CONF_CONTROLLER_MODEL):
                value = device_config.get(key)
                if value:
                    model_values.add(value)
            parts = device_id.split("_")
            if len(parts) >= 3:
                model_values.add(parts[2])

            matches = find_profiles_for_device(
                device_config.get(CONF_CATEGORY), model_values
            )
            if matches:
                profile = next(iter(matches.values()))
                if profile.profile_id != device_config.get(CONF_PROFILE_ID):
                    updated[CONF_PROFILE_ID] = profile.profile_id
                    updated[CONF_CONTROLLER_MODEL] = profile.controller_model
                    updated[CONF_HA_PLATFORMS] = list(profile.ha_platforms)
                    updated[CONF_ENTITY_KIND] = profile.entity_kind
                    changed = True
            new_devices[device_id] = updated

        if changed:
            hass.config_entries.async_update_entry(
                entry,
                data={**entry.data, CONF_DEVICES: new_devices},
                version=3,
            )
        else:
            hass.config_entries.async_update_entry(entry, version=3)
    return True


async def async_setup(hass: HomeAssistant, config: dict):
    hass.data.setdefault(DOMAIN, {})
    if not hass.services.has_service(DOMAIN, SERVICE_APPLY_PRESET):
        www_dir = str(Path(__file__).parent / "www")
        await hass.http.async_register_static_paths(
            [
                StaticPathConfig(
                    "/panasonic_smart_china",
                    www_dir,
                    cache_headers=False,
                )
            ]
        )

        async def async_handle_apply_preset(call: ServiceCall) -> None:
            """处理面向场景、自动化及前端卡片的批量设置服务。"""
            await _async_apply_preset(hass, call)

        hass.services.async_register(
            DOMAIN,
            SERVICE_APPLY_PRESET,
            async_handle_apply_preset,
            schema=APPLY_PRESET_SCHEMA,
        )
    return True


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry):
    hass.data.setdefault(DOMAIN, {})

    # Register the account before forwarding platforms so every appliance can
    # reference an existing parent by its device-registry id.
    account_device_id = _async_create_account_device(hass, entry)
    hass.data[DOMAIN][entry.entry_id] = {
        "client": PanasonicApiClient(hass, entry.data.get(CONF_SSID)),
        "account_device_id": account_device_id,
    }

    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    return True


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry):
    unload_ok = await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
    if unload_ok:
        hass.data.get(DOMAIN, {}).pop(entry.entry_id, None)
    return unload_ok
