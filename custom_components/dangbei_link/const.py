"""Constants for the DangbeiLink integration."""
from __future__ import annotations

from dataclasses import dataclass

from homeassistant.const import Platform

DOMAIN = "dangbei_link"

CONF_DEVICE_ID = "device_id"
CONF_TO_ID = "to_id"
CONF_FROM_ID = "from_id"
CONF_MSG_TYPE = "msg_type"
CONF_BLUETOOTH_MAC = "bluetooth_mac"
CONF_DEVICE_NAME = "device_name"
CONF_DEVICE_MODEL = "device_model"
CONF_HOST_NAME = "host_name"
CONF_MAC = "mac"
CONF_WIFI_MAC = "wifi_mac"
CONF_ROM_VERSION = "rom_version"
CONF_SN = "sn"
CONF_POWER_OFF_CONFIRM = "power_off_confirm"
CONF_POWER_OFF_CONFIRM_DELAY = "power_off_confirm_delay"
CONF_WOL_ESPHOME_DEVICE = "wol_esphome_device"
CONF_WOL_ACTION_START = "wol_action_start"
CONF_WOL_ACTION_STOP = "wol_action_stop"
CONF_WOL_MAC_ARG = "wol_mac_arg"
CONF_WOL_BROADCAST_DURATION = "wol_broadcast_duration"
CONF_STATUS_POLL_INTERVAL = "status_poll_interval"

DEFAULT_PORT = 6689
DEFAULT_TO_ID = "fczAs/bZ2lc="
DEFAULT_FROM_ID = "tYbuTOjizjQ="
DEFAULT_MSG_TYPE = "HB7FxtN64oc="
DEFAULT_POWER_OFF_CONFIRM = True
DEFAULT_POWER_OFF_CONFIRM_DELAY = 1.0
DEFAULT_WOL_ACTION_START = "dangbei_adv_start"
DEFAULT_WOL_ACTION_STOP = "dangbei_adv_stop"
DEFAULT_WOL_MAC_ARG = "mac"
DEFAULT_WOL_BROADCAST_DURATION = 5
DEFAULT_STATUS_POLL_INTERVAL = 10
DEVICE_MANUFACTURER = "Dangbei"
DEVICE_MODEL = "Projector"

COMMAND_FROM = 900

MIN_STATUS_POLL_INTERVAL = 5
MAX_STATUS_POLL_INTERVAL = 60
FAST_STATUS_POLL_INTERVAL = 1
MIN_WOL_BROADCAST_DURATION = 1
MAX_WOL_BROADCAST_DURATION = 120
TURN_ON_CONFIRM_TIMEOUT = 30
TURN_OFF_CONFIRM_TIMEOUT = 45
REQUIRED_CONFIRM_MATCHES = 2


@dataclass(frozen=True, slots=True)
class CommandSpec:
    """Describes a single projector command."""

    value: str
    command_type: str = "Operation"
    params: str = ""


CMD_UP = "up"
CMD_DOWN = "down"
CMD_LEFT = "left"
CMD_RIGHT = "right"
CMD_OK = "ok"
CMD_BACK = "back"
CMD_HOME = "home"
CMD_MENU = "menu"
CMD_VOLUME_UP = "volume_up"
CMD_VOLUME_DOWN = "volume_down"
CMD_POWER_OFF = "power_off"
CMD_SIDE_MENU = "side_menu"
CMD_FIND_REMOTE = "find_remote"
CMD_SCREENSHOT = "screenshot"
CMD_AUTO_FOCUS = "auto_focus"
CMD_LAUNCHER_MODE_STANDARD = "launcher_mode_standard"
CMD_LAUNCHER_MODE_CHILD = "launcher_mode_child"
CMD_LAUNCHER_MODE_ELDER = "launcher_mode_elder"
CMD_OPEN_BILIBILI = "open_bilibili"
CMD_OPEN_TENCENT_VIDEO = "open_tencent_video"

COMMANDS: dict[str, CommandSpec] = {
    CMD_UP: CommandSpec("1"),
    CMD_DOWN: CommandSpec("2"),
    CMD_LEFT: CommandSpec("3"),
    CMD_RIGHT: CommandSpec("4"),
    CMD_OK: CommandSpec("5"),
    CMD_BACK: CommandSpec("6"),
    CMD_HOME: CommandSpec("7"),
    CMD_MENU: CommandSpec("8"),
    CMD_VOLUME_UP: CommandSpec("9"),
    CMD_VOLUME_DOWN: CommandSpec("10"),
    CMD_POWER_OFF: CommandSpec("11"),
    CMD_SIDE_MENU: CommandSpec("12"),
    CMD_FIND_REMOTE: CommandSpec("101", command_type="Tool"),
    # Screenshot, focus, launcher-mode, and app-start commands are not normal
    # Operation key events. They were verified against a Dangbei D3X over LAN.
    CMD_SCREENSHOT: CommandSpec("111", command_type="Tool"),
    CMD_AUTO_FOCUS: CommandSpec("103", command_type="Tool"),
    CMD_LAUNCHER_MODE_STANDARD: CommandSpec("107", command_type="Tool", params="1"),
    CMD_LAUNCHER_MODE_CHILD: CommandSpec("107", command_type="Tool", params="2"),
    CMD_LAUNCHER_MODE_ELDER: CommandSpec("107", command_type="Tool", params="3"),
    CMD_OPEN_BILIBILI: CommandSpec(
        "1000",
        command_type="App",
        params='{"id":6884,"packageName":"com.xiaodianshi.tv.yst"}',
    ),
    CMD_OPEN_TENCENT_VIDEO: CommandSpec(
        "1000",
        command_type="App",
        params='{"id":7842,"packageName":"com.ktcp.video"}',
    ),
}

BUTTON_COMMANDS: tuple[str, ...] = (
    CMD_UP,
    CMD_DOWN,
    CMD_LEFT,
    CMD_RIGHT,
    CMD_OK,
    CMD_BACK,
    CMD_HOME,
    CMD_MENU,
    CMD_VOLUME_UP,
    CMD_VOLUME_DOWN,
    CMD_SIDE_MENU,
    CMD_FIND_REMOTE,
    CMD_SCREENSHOT,
    CMD_AUTO_FOCUS,
    CMD_LAUNCHER_MODE_STANDARD,
    CMD_LAUNCHER_MODE_CHILD,
    CMD_LAUNCHER_MODE_ELDER,
    CMD_OPEN_BILIBILI,
    CMD_OPEN_TENCENT_VIDEO,
    CMD_POWER_OFF,
)

COMMAND_ICONS: dict[str, str] = {
    CMD_UP: "mdi:arrow-up-bold",
    CMD_DOWN: "mdi:arrow-down-bold",
    CMD_LEFT: "mdi:arrow-left-bold",
    CMD_RIGHT: "mdi:arrow-right-bold",
    CMD_OK: "mdi:checkbox-marked-circle",
    CMD_BACK: "mdi:keyboard-return",
    CMD_HOME: "mdi:home",
    CMD_MENU: "mdi:menu",
    CMD_VOLUME_UP: "mdi:volume-plus",
    CMD_VOLUME_DOWN: "mdi:volume-minus",
    CMD_SIDE_MENU: "mdi:view-split-vertical",
    CMD_FIND_REMOTE: "mdi:home-search",
    CMD_SCREENSHOT: "mdi:camera",
    CMD_AUTO_FOCUS: "mdi:focus-auto",
    CMD_LAUNCHER_MODE_STANDARD: "mdi:account",
    CMD_LAUNCHER_MODE_CHILD: "mdi:account-child",
    CMD_LAUNCHER_MODE_ELDER: "mdi:account-group",
    CMD_OPEN_BILIBILI: "mdi:television-play",
    CMD_OPEN_TENCENT_VIDEO: "mdi:television-play",
    CMD_POWER_OFF: "mdi:power",
}

PLATFORMS: list[Platform] = [
    Platform.BUTTON,
    Platform.CAMERA,
    Platform.REMOTE,
    Platform.BINARY_SENSOR,
]
