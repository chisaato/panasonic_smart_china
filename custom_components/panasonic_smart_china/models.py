"""Shared device model definitions for Panasonic Smart China."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

PLATFORM_CLIMATE = "climate"
PLATFORM_SELECT = "select"

ENTITY_KIND_DUCTED_AC = "ducted_ac"
ENTITY_KIND_BATHROOM_HEATER = "bathroom_heater"

PROTOCOL_AC_STATUS = "ac_status"
PROTOCOL_BATHROOM_HEATER = "bathroom_heater"

TOKEN_STRATEGY_DEVICE_ID_SHA512 = "device_id_sha512"


@dataclass(frozen=True)
class PanasonicEndpoint:
    """Description of a Panasonic cloud control endpoint."""

    path: str
    request_id: int
    require_results: bool
    required_result_keys: frozenset[str] = frozenset()
    allow_non_json_response: bool = False


@dataclass(frozen=True)
class PanasonicWindDirection:
    """One controllable wind-direction axis on an AC unit."""

    field: str
    name: str
    options: dict[str, int]


@dataclass(frozen=True)
class PanasonicProfile:
    """Capability and protocol description for a supported device family."""

    profile_id: str
    controller_model: str
    name: str
    category_ids: frozenset[str]
    ha_platforms: tuple[str, ...]
    entity_kind: str
    protocol: str
    status_endpoint: PanasonicEndpoint
    set_endpoint: PanasonicEndpoint
    model_ids: frozenset[str] = frozenset()
    token_strategy: str = TOKEN_STRATEGY_DEVICE_ID_SHA512
    temp_scale: int = 1
    default_hvac_mode: Any | None = None
    # Raw status value that means "on" / "off". Old ducted firmware uses 1/0,
    # the 2024+ AirconCommon/AirconWH protocol uses 48/49.
    status_on_value: int = 1
    status_off_value: int = 0
    hvac_mapping: dict[Any, int] = field(default_factory=dict)
    fan_mapping: dict[str, int] = field(default_factory=dict)
    fan_payload_overrides: dict[str, dict[str, Any]] = field(default_factory=dict)
    safe_status_keys: frozenset[str] = frozenset()
    # Values merged into the set payload (defaults only fill missing keys,
    # overrides always win over both status and requested changes).
    set_payload_defaults: dict[str, Any] = field(default_factory=dict)
    set_payload_overrides: dict[str, Any] = field(default_factory=dict)
    cookie_required: bool = False
    referer_template: str | None = None
    extra_control_headers: dict[str, str] = field(default_factory=dict)
    # Wind-direction axes exposed as select entities (e.g. portraitWindSet).
    wind_directions: tuple[PanasonicWindDirection, ...] = ()

    def matches_category(self, category_id: str | None) -> bool:
        """Return whether this profile supports a Panasonic category id."""
        return bool(category_id and category_id in self.category_ids)

    def build_set_payload(
        self, changes: dict[str, Any], current_params: dict[str, Any]
    ) -> dict[str, Any]:
        """Build a cloud write payload via read-modify-write.

        Merge order: defaults -> echoed safe status keys -> requested changes
        -> profile overrides (which always win).
        """
        params = dict(self.set_payload_defaults)
        params.update({k: v for k, v in current_params.items() if k in self.safe_status_keys})
        params.update(changes)
        params.update(self.set_payload_overrides)
        return params

    def matches_device(
        self,
        category_id: str | None,
        model_values: set[str] | frozenset[str] | None = None,
    ) -> bool:
        """Return whether this profile supports a concrete cloud device."""
        if not self.matches_category(category_id):
            return False
        if not self.model_ids:
            return True
        normalized_models = {
            value.strip().upper()
            for value in (model_values or set())
            if value and value.strip()
        }
        supported_models = {value.upper() for value in self.model_ids}
        return bool(normalized_models & supported_models)
