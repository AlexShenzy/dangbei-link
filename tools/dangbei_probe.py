#!/usr/bin/env python3
"""Safely probe observed Dangbei LAN WebSocket commands.

Every invocation first sends the anonymous ``Tool/112`` handshake and derives
the short-lived session fields from its reply. Text WebSocket requests and
responses are printed in formatted form by default for protocol inspection.
Use ``--no-wire-log`` to suppress those sensitive diagnostic fields.

Examples:
    python3 tools/dangbei_probe.py --host 192.168.0.201 info
    python3 tools/dangbei_probe.py --host 192.168.0.201 list
    python3 tools/dangbei_probe.py --host 192.168.0.201 run auto-focus --execute

``run`` can change projector state. It is blocked unless ``--execute`` is
provided, and each invocation sends exactly one command.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
import time
from dataclasses import dataclass
from typing import Any

import aiohttp

DEFAULT_PORT = 6689
HANDSHAKE_TIMEOUT = 5.0
RESPONSE_WAIT_DEFAULT = 8.0
# Community defaults used by DangbeiLink. Some projectors return empty session
# fields to an anonymous 112 handshake, while still accepting this envelope.
DEFAULT_TO_ID = "fczAs/bZ2lc="
DEFAULT_FROM_ID = "tYbuTOjizjQ="
DEFAULT_MESSAGE_TYPE = "HB7FxtN64oc="


@dataclass(frozen=True, slots=True)
class Probe:
    """One observed command, with a deliberately conservative label."""

    key: str
    description: str
    command: str
    value: str
    params: str = ""
    changes_state: bool = True
    category: str = "通用"


REMOTE_KEYS = {
    "up": ("上", "1"),
    "down": ("下", "2"),
    "left": ("左", "3"),
    "right": ("右", "4"),
    "ok": ("确认 / 当前应用播放暂停候选", "5"),
    "back": ("返回", "6"),
    "home": ("主页", "7"),
    "menu": ("菜单", "8"),
    "volume-up": ("音量+", "9"),
    "volume-down": ("音量-", "10"),
    "power": ("电源切换（可能关机）", "11"),
    "side-menu": ("侧边快捷菜单", "12"),
}

PROBES: dict[str, Probe] = {
    f"remote-{key}": Probe(
        key=f"remote-{key}",
        description=f"遥控键：{name}",
        command="Operation",
        value=value,
        category="基础遥控",
    )
    for key, (name, value) in REMOTE_KEYS.items()
}

PROBES.update({
    "find-remote": Probe(
        key="find-remote",
        description="寻找遥控器",
        command="Tool",
        value="101",
        category="基础遥控",
    ),
    "auto-focus": Probe(
        key="auto-focus",
        description="自动对焦（D3X 现场验证）",
        command="Tool",
        value="103",
        category="画面校正",
    ),
    "auto-keystone-candidate": Probe(
        key="auto-keystone-candidate",
        description="自动梯形校正候选（Tool/104；D3X 无 ACK，尚未观察到实际效果）",
        command="Tool",
        value="104",
        category="画面校正",
    ),
    "screenshot-cloud": Probe(
        key="screenshot-cloud",
        description="截图并上传当贝云，回包会给出图片 URL",
        command="Tool",
        value="111",
        category="截图",
    ),
    "installed-apps": Probe(
        key="installed-apps",
        description="查询已安装应用列表（抓包验证为 App/1002）",
        command="App",
        value="1002",
        changes_state=False,
        category="应用快开",
    ),
    "open-bilibili": Probe(
        key="open-bilibili",
        description="启动哔哩哔哩 TV 版（com.xiaodianshi.tv.yst）",
        command="App",
        value="1000",
        params='{"id":6884,"packageName":"com.xiaodianshi.tv.yst"}',
        category="应用快开",
    ),
    "open-tencent-video": Probe(
        key="open-tencent-video",
        description="启动腾讯视频 TV 版（com.ktcp.video）",
        command="App",
        value="1000",
        params='{"id":7842,"packageName":"com.ktcp.video"}',
        category="应用快开",
    ),
    "open-gallery": Probe(
        key="open-gallery",
        description="启动当贝云相册（com.dangbei.yungallery）",
        command="App",
        value="1000",
        params='{"id":7848,"packageName":"com.dangbei.yungallery"}',
        category="应用快开",
    ),
    "cast-endpoint": Probe(
        key="cast-endpoint",
        description="查询本机投屏服务端点（回包 Remote/56，含局域网端口）",
        command="Universal",
        value="2001",
        changes_state=False,
        category="投屏",
    ),
    "launcher-mode-status": Probe(
        key="launcher-mode-status",
        description="查询当贝桌面模式状态（回包 Remote/64 的 message.mode）",
        command="Universal",
        value="3007",
        params='{"commanderCode":106,"commanderType":6,"from":900}',
        changes_state=False,
        category="桌面模式",
    ),
    "launcher-mode-1": Probe(
        key="launcher-mode-1",
        description="切换当贝桌面模式候选 1（标准 / 少儿 / 长辈之一）",
        command="Tool",
        value="107",
        params="1",
        category="桌面模式",
    ),
    "launcher-mode-2": Probe(
        key="launcher-mode-2",
        description="切换当贝桌面模式候选 2（标准 / 少儿 / 长辈之一）",
        command="Tool",
        value="107",
        params="2",
        category="桌面模式",
    ),
    "launcher-mode-3": Probe(
        key="launcher-mode-3",
        description="切换当贝桌面模式候选 3（标准 / 少儿 / 长辈之一）",
        command="Tool",
        value="107",
        params="3",
        category="桌面模式",
    ),
})

UNOBSERVED_CAPABILITIES = (
    "当前音量读取",
    "当前应用专用的播放/暂停、快进、后退、上一集、下一集",
    "HDMI / 内置系统输入源切换",
)


@dataclass(frozen=True, slots=True)
class Session:
    """Fields learned from a live 112 reply, rather than copied from a PCAP."""

    device_id: str
    from_id: str
    to_id: str
    sn: str
    message_type: str
    device_info: dict[str, Any]


@dataclass(frozen=True, slots=True)
class WireLogger:
    """Print the actual text WebSocket payloads in a copyable format."""

    enabled: bool = True

    def emit_text(self, direction: str, raw: str) -> None:
        """Write one text frame to stderr, pretty-printing JSON where possible."""
        if not self.enabled:
            return
        try:
            rendered = json.dumps(
                json.loads(raw), ensure_ascii=False, indent=2
            )
        except ValueError:
            rendered = raw
        stamp = time.strftime("%Y-%m-%d %H:%M:%S")
        print(f"\n===== {stamp} WebSocket {direction} =====", file=sys.stderr)
        print(rendered, file=sys.stderr)
        print("===== end =====", file=sys.stderr)

    def emit_binary(self, direction: str, payload: bytes) -> None:
        """Print a bounded hexadecimal preview for an unexpected binary frame."""
        if not self.enabled:
            return
        preview = payload[:512].hex(" ")
        suffix = " (仅显示前 512 字节)" if len(payload) > 512 else ""
        stamp = time.strftime("%Y-%m-%d %H:%M:%S")
        print(f"\n===== {stamp} WebSocket {direction} binary =====", file=sys.stderr)
        print(f"{len(payload)} bytes{suffix}\n{preview}", file=sys.stderr)
        print("===== end =====", file=sys.stderr)


def handshake_payload() -> dict[str, Any]:
    """Return the anonymous discovery payload observed in the official app."""
    return {
        "sn": "",
        "data": {
            "command": {
                "value": "112",
                "params": "",
                "command": "Tool",
                "from": 900,
            },
            "toDeviceId": "",
        },
        "toId": "",
        "fromId": "",
        "type": "",
    }


def describe_message(payload: dict[str, Any]) -> str:
    """Render useful reply content without exposing session identifiers."""
    data = payload.get("data")
    if not isinstance(data, dict):
        return "收到 JSON 回包（无 data 字段）"

    info = data.get("deviceInfo")
    if isinstance(info, dict):
        return (
            "设备信息："
            f"名称={info.get('deviceName', '')!s}，"
            f"型号={info.get('deviceModel', '')!s}，"
            f"ROM={info.get('romVersion', '')!s}"
        )
    screenshot = data.get("screenshot")
    if isinstance(screenshot, dict):
        return f"截图回包：url={screenshot.get('url', '')!s}"
    upload = data.get("upload")
    if isinstance(upload, list):
        packages = [
            str(item.get("packageName", ""))
            for item in upload
            if isinstance(item, dict)
        ]
        return f"已安装应用列表回包：{len(packages)} 项\n" + "\n".join(packages)
    command = data.get("command")
    if isinstance(command, dict):
        params = command.get("params", "")
        try:
            decoded_params = json.loads(params)
            if (
                isinstance(decoded_params, dict)
                and decoded_params.get("code") == 56
                and isinstance(decoded_params.get("messageString"), str)
            ):
                endpoint = json.loads(decoded_params["messageString"])
                return (
                    "投屏端点回包："
                    f"ip={endpoint.get('ip', '')!s} "
                    f"port={endpoint.get('port', '')!s} "
                    f"h265={endpoint.get('h265', '')!s}"
                )
            params = json.dumps(decoded_params, ensure_ascii=False)
        except (TypeError, ValueError):
            pass
        return (
            "命令回包："
            f"command={command.get('command', '')!s} "
            f"value={command.get('value', '')!s} "
            f"params={params!s}"
        )
    return "收到 JSON 回包（未识别的 data 内容）"


async def send_json(
    ws: aiohttp.ClientWebSocketResponse, payload: dict[str, Any], wire: WireLogger
) -> None:
    """Send a JSON text frame and log the exact compact JSON text sent."""
    raw = json.dumps(payload, ensure_ascii=False, separators=(",", ":"))
    wire.emit_text("请求", raw)
    await ws.send_str(raw)


async def send_text(
    ws: aiohttp.ClientWebSocketResponse, payload: str, wire: WireLogger
) -> None:
    """Send a text frame while retaining an inspectable protocol log."""
    wire.emit_text("请求", payload)
    await ws.send_str(payload)


async def receive_json(
    ws: aiohttp.ClientWebSocketResponse, timeout: float, wire: WireLogger
) -> dict[str, Any] | None:
    """Receive one JSON WebSocket text frame, ignoring non-JSON frames."""
    while True:
        message = await asyncio.wait_for(ws.receive(), timeout=timeout)
        if message.type == aiohttp.WSMsgType.TEXT:
            wire.emit_text("响应", message.data)
            try:
                decoded = json.loads(message.data)
            except ValueError:
                continue
            if isinstance(decoded, dict):
                return decoded
        if message.type == aiohttp.WSMsgType.BINARY:
            wire.emit_binary("响应", message.data)
            continue
        if message.type == aiohttp.WSMsgType.ERROR:
            raise RuntimeError(f"WebSocket error: {ws.exception()}")
        if message.type in {
            aiohttp.WSMsgType.CLOSED,
            aiohttp.WSMsgType.CLOSE,
            aiohttp.WSMsgType.CLOSING,
        }:
            raise RuntimeError("WebSocket was closed by the projector")


async def establish_session(
    ws: aiohttp.ClientWebSocketResponse, wire: WireLogger, args: argparse.Namespace
) -> Session:
    """Run Tool/112 and obtain the session orientation used by the phone app."""
    await send_json(ws, handshake_payload(), wire)
    reply = await receive_json(ws, HANDSHAKE_TIMEOUT, wire)
    if reply is None:
        raise RuntimeError("112 handshake did not return a JSON reply")
    data = reply.get("data")
    if not isinstance(data, dict):
        raise RuntimeError("112 response has no data object")
    info = data.get("deviceInfo")
    if not isinstance(info, dict):
        raise RuntimeError("112 response has no deviceInfo object")

    device_id = str(info.get("deviceId") or "").strip()
    # Inbound reply: formId is the phone's destination, toId is its source.
    to_id = args.to_id or str(reply.get("formId") or "").strip() or DEFAULT_TO_ID
    from_id = args.from_id or str(reply.get("toId") or "").strip() or DEFAULT_FROM_ID
    sn = args.sn or str(reply.get("sn") or "").strip()
    message_type = (
        args.message_type
        or str(reply.get("type") or "").strip()
        or DEFAULT_MESSAGE_TYPE
    )
    missing = [
        name
        for name, value in {
            "deviceId": device_id,
            "type": message_type,
        }.items()
        if not value
    ]
    if missing:
        raise RuntimeError("112 response is missing: " + ", ".join(missing))
    return Session(device_id, from_id, to_id, sn, message_type, info)


def command_payload(session: Session, probe: Probe) -> dict[str, Any]:
    """Build the observed app envelope for one post-handshake command."""
    return {
        "fromId": session.from_id,
        "toId": session.to_id,
        "sn": session.sn,
        "type": session.message_type,
        "data": {
            "command": {
                "command": probe.command,
                "from": 900,
                "params": probe.params,
                "value": probe.value,
            },
            "fresh": False,
            "launcherCode": 0,
            "toDeviceId": session.device_id,
        },
    }


async def run(args: argparse.Namespace) -> int:
    url = f"ws://{args.host}:{args.port}"
    timeout = aiohttp.ClientTimeout(total=HANDSHAKE_TIMEOUT + args.wait + 5)
    wire = WireLogger(enabled=args.wire_log)
    async with aiohttp.ClientSession(timeout=timeout) as client:
        async with client.ws_connect(url, heartbeat=None) as ws:
            if args.action == "absolute-volume":
                if not 0 <= args.level <= 100:
                    raise RuntimeError("绝对音量必须在 0 到 100 之间")
                if not args.execute:
                    print(f"未执行：将尝试设置绝对音量为 {args.level}")
                    print("这是旧版明文协议候选。加 --execute 才会发送一次。")
                    return 0
                print("发送明文握手：model")
                await send_text(ws, "model", wire)
                try:
                    reply = await receive_json(ws, HANDSHAKE_TIMEOUT, wire)
                    if reply is not None:
                        print(describe_message(reply))
                except asyncio.TimeoutError:
                    print("明文握手未收到 JSON 回包，仍将测试绝对音量指令。")
                command = f'lerad_volumn#&&#{{"absolute":{args.level}}}'
                print(f"发送一次：绝对音量候选 {args.level}")
                await send_text(ws, command, wire)
                try:
                    reply = await receive_json(ws, args.wait, wire)
                except asyncio.TimeoutError:
                    reply = None
                if reply is None:
                    print("结果：命令已发送，但未收到 JSON 回包；请目视确认音量变化。")
                else:
                    print(describe_message(reply))
                    print("结果：命令已发送且收到回包；请目视确认音量变化。")
                return 0

            session = await establish_session(ws, wire, args)
            print(
                "握手成功："
                f"{session.device_info.get('deviceName', '')} "
                f"({session.device_info.get('deviceModel', '')}, "
                f"ROM {session.device_info.get('romVersion', '')})"
            )
            if args.action == "info":
                return 0
            if args.action == "list":
                for probe in PROBES.values():
                    state = "会改变投影状态" if probe.changes_state else "只读查询"
                    print(f"[{probe.category}] {probe.key}: {probe.description}；{state}")
                print("[实验性] absolute-volume：旧版明文协议的绝对音量写入测试")
                print("[未发现协议] " + "、".join(UNOBSERVED_CAPABILITIES))
                return 0

            probe = PROBES[args.probe]
            if not args.execute:
                print(f"未执行：{probe.description}")
                print("这是安全预览。确认投影仪当前可以被操作后，加 --execute 才会发送一次。")
                return 0

            print(f"发送一次：{probe.description}")
            await send_json(ws, command_payload(session, probe), wire)
            deadline = time.monotonic() + args.wait
            replies = 0
            while (remaining := deadline - time.monotonic()) > 0:
                try:
                    reply = await receive_json(ws, remaining, wire)
                except asyncio.TimeoutError:
                    break
                if reply is None:
                    break
                replies += 1
                print(describe_message(reply))
            if replies:
                print("结果：命令已发送，且收到了投影仪回包；请同时目视确认投影画面实际效果。")
            else:
                print("结果：命令已通过 WebSocket 发送，但等待期内没有可识别回包；请目视确认效果。")
    return 0


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--host", required=True, help="投影仪 IP 或主机名")
    parser.add_argument("--port", type=int, default=DEFAULT_PORT, help="默认 6689")
    parser.add_argument(
        "--from-id",
        default="",
        help="可选：官方 App 抓包里的 fromId，匿名会话命令不生效时使用",
    )
    parser.add_argument(
        "--to-id",
        default="",
        help="可选：官方 App 抓包里的 toId，匿名会话命令不生效时使用",
    )
    parser.add_argument(
        "--sn",
        default="",
        help="可选：官方 App 抓包里的 sn，匿名会话命令不生效时使用",
    )
    parser.add_argument(
        "--message-type",
        default="",
        help="可选：官方 App 抓包里的 type，默认采用 112 回包或集成默认值",
    )
    parser.add_argument("--wait", type=float, default=RESPONSE_WAIT_DEFAULT, help="发送后等待回包的秒数，默认 8")
    parser.add_argument(
        "--wire-log",
        action=argparse.BooleanOptionalAction,
        default=True,
        help="格式化打印每条 WebSocket 请求/响应（默认开启；含会话字段）",
    )
    subparsers = parser.add_subparsers(dest="action", required=True)
    subparsers.add_parser("info", help="只做 112 握手并显示设备信息")
    subparsers.add_parser("list", help="列出可探测项目，不发送控制命令")
    volume_parser = subparsers.add_parser(
        "absolute-volume", help="测试旧版明文协议的绝对音量写入"
    )
    volume_parser.add_argument("--level", type=int, required=True, help="目标音量，0 到 100")
    volume_parser.add_argument("--execute", action="store_true", help="明确允许设置一次音量")
    run_parser = subparsers.add_parser("run", help="预览或发送一个探测命令")
    run_parser.add_argument("probe", choices=sorted(PROBES))
    run_parser.add_argument(
        "--wait",
        type=float,
        default=argparse.SUPPRESS,
        help="发送后等待回包的秒数（也可在 run 前指定），默认 8",
    )
    run_parser.add_argument("--execute", action="store_true", help="明确允许发送一次会改变状态的命令")
    return parser.parse_args()


def main() -> int:
    try:
        return asyncio.run(run(parse_args()))
    except (aiohttp.ClientError, asyncio.TimeoutError, OSError, RuntimeError) as err:
        print(f"探测失败：{err}", file=sys.stderr)
        return 2
    except KeyboardInterrupt:
        print("已取消。", file=sys.stderr)
        return 130


if __name__ == "__main__":
    raise SystemExit(main())
