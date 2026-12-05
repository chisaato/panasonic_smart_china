"""Verified profile for 0900 AirconCommon / AirconWH wall-mounted AC units.

These are the units served by the ``ca/cn/0900/AirconCommon`` and
``ca/cn/0900/AirconWH`` control pages of the Panasonic Smart China app.
They speak the *new protocol*: status is still read from
``ACDevGetStatusInfoAW`` but writes go to ``ACDevSetStatusNewProtocol``.
Values below mirror the enums shipped in the official control-page JS.
"""

from __future__ import annotations

from homeassistant.components.climate.const import (
    FAN_AUTO,
    FAN_HIGH,
    FAN_LOW,
    FAN_MEDIUM,
    HVACMode,
)

from ..models import (
    ENTITY_KIND_DUCTED_AC,
    PLATFORM_CLIMATE,
    PLATFORM_SELECT,
    PROTOCOL_AC_STATUS,
    PanasonicEndpoint,
    PanasonicProfile,
    PanasonicWindDirection,
)
from .ducted_ac_0900 import FAN_MAX, FAN_MIN

# RUN_STATUS from the control page JS (note: inverted vs. the old ducted unit).
RUN_STATUS_ON = 48
RUN_STATUS_OFF = 49

# RUN_MODE from the control page JS.
RUN_MODE_AUTO = 65
RUN_MODE_COOL = 66
RUN_MODE_HEAT = 67
RUN_MODE_DRY = 68
RUN_MODE_FAN = 69

# WIND_SET / windSetAry from the control page JS.
WIND_SET_AUTO = 65
WIND_SET_MIN = 49
WIND_SET_LOW = 50
WIND_SET_MEDIUM = 52
WIND_SET_HIGH = 54
WIND_SET_MAX = 55

# Wind-direction option sets for the verified units (upType=1, leftType=1).
# Values come from portraitWindSetAryOne (DA) / orientationWindSetAry (UA)
# in the official control-page JS app.648b9fc8.js.
# The portrait options are ordered from top to bottom by the control page
# (direction_up01@3x .. direction_up05@3x): 方向1 is the highest position
# (confirmed on-device) and 方向5 the lowest.
PORTRAIT_WIND_OPTIONS = {
    "方向1（最高）": 65,
    "方向2": 68,
    "方向3": 67,
    "方向4": 69,
    "方向5（最低）": 66,
    "自动": 70,
}
ORIENTATION_WIND_OPTIONS = {
    "正对": 67,
    "最左": 66,
    "偏左": 108,
    "偏右": 87,
    "最右": 65,
    "自动": 64,
}

# Fields accepted by ACDevSetStatusNewProtocol (the JS PARAMS template plus
# the optional capability fields). Keeping the set narrow avoids echoing
# read-only fields such as ``e017f`` or ``alarmCode`` back to the cloud.
SAFE_STATUS_KEYS = frozenset(
    {
        "runStatus",
        "setTemperature",
        "runMode",
        "windSet",
        "portraitWindSet",
        "orientationWindSet",
        "cleanSet",
        "buzzer",
        "ervWind",
        "ervMode",
        "scene",
    }
)

AIRCON_COMMON_2024_0900_PROFILE = PanasonicProfile(
    profile_id="aircon_common_2024_0900",
    controller_model="CZ-AirconCommon-2024",
    name="Panasonic 0900 AirconCommon / AirconWH (new protocol)",
    category_ids=frozenset({"0900"}),
    model_ids=frozenset(
        {
            "CS-Y18KT10N",  # 我的空调 / AirconCommon-2024-01 (2P)
            "CS-PY18KS10",  # AirconWH-2022-02
            "CS-PR9KR10",  # AirconWH-2022-02
        }
    ),
    ha_platforms=(PLATFORM_CLIMATE, PLATFORM_SELECT),
    entity_kind=ENTITY_KIND_DUCTED_AC,
    protocol=PROTOCOL_AC_STATUS,
    status_endpoint=PanasonicEndpoint(
        path="ACDevGetStatusInfoAW",
        request_id=100,
        require_results=True,
        required_result_keys=frozenset({"runStatus"}),
    ),
    set_endpoint=PanasonicEndpoint(
        path="ACDevSetStatusNewProtocol",
        request_id=200,
        require_results=False,
    ),
    temp_scale=1,
    status_on_value=RUN_STATUS_ON,
    status_off_value=RUN_STATUS_OFF,
    default_hvac_mode=HVACMode.COOL,
    hvac_mapping={
        HVACMode.AUTO: RUN_MODE_AUTO,
        HVACMode.COOL: RUN_MODE_COOL,
        HVACMode.HEAT: RUN_MODE_HEAT,
        HVACMode.DRY: RUN_MODE_DRY,
        HVACMode.FAN_ONLY: RUN_MODE_FAN,
    },
    fan_mapping={
        FAN_AUTO: WIND_SET_AUTO,
        FAN_MIN: WIND_SET_MIN,
        FAN_LOW: WIND_SET_LOW,
        FAN_MEDIUM: WIND_SET_MEDIUM,
        FAN_HIGH: WIND_SET_HIGH,
        FAN_MAX: WIND_SET_MAX,
    },
    safe_status_keys=SAFE_STATUS_KEYS,
    # The JS always sends buzzer=65 and these zero placeholders.
    set_payload_defaults={"ervWind": 0, "ervMode": 0, "scene": 0},
    set_payload_overrides={"buzzer": 65},
    wind_directions=(
        PanasonicWindDirection(
            field="portraitWindSet", name="上下风向", options=PORTRAIT_WIND_OPTIONS
        ),
        PanasonicWindDirection(
            field="orientationWindSet", name="左右风向", options=ORIENTATION_WIND_OPTIONS
        ),
    ),
    referer_template=(
        "https://app.psmartcloud.com/ca/cn/0900/"
        "AirconCommon/index.html?deviceId={device_id}"
    ),
)
