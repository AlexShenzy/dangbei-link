# DangbeiLink

Home Assistant 自定义集成，通过局域网 WebSocket 直连当贝投影仪，在 HA 中提供遥控按钮、`remote` 电源实体、在线状态，以及可选的远程开机能力（通过 ESPHome 设备 BLE 广播）。

仓库地址：<https://github.com/AlexShenzy/dangbei-link>

## 功能

集成会创建一个 `DangbeiLink` 设备，包含：

- 20 个 `button` 实体：基础遥控按键、`auto_focus`、标准 / 少儿 / 长辈桌面模式切换，以及 `open_bilibili`、`open_tencent_video` 应用快开
- 1 个 `camera` 实体：`screenshot`，访问实体时获取并显示投影仪当前画面
- 1 个 `remote` 实体：名称显示为 `Power`，支持 `remote.send_command`、`remote.turn_on`、`remote.turn_off`
- 1 个 `binary_sensor` 实体：`online`，用于反映投影仪 WebSocket 是否在线
- 配置流程会尝试通过 mDNS 发现投影仪，并通过 112 WebSocket 握手读取 `device_id`、MAC、设备名称、型号、ROM 等信息

如果在选项中选择了一个已接入 HA 的 ESPHome 设备作为唤醒设备，还会新增：

- 1 个 `binary_sensor` 实体：`esphome_online`，挂在投影仪设备下，用于反映该 ESPHome 节点的唤醒 action 是否已注册（即节点是否在线）
- `remote.turn_on` 会调用该节点 `api.actions` 中的开始广播 action，触发 BLE 广播唤醒投影仪，并在配置的广播时长后自动调用停止广播 action
- 每次开机调用时，HA 会把投影仪的 `mac`（Wi-Fi MAC）作为参数传给 action，无需提前下发

发送 `power_off` 后，集成会按默认 1 秒延迟自动补发一次 `ok`，用于关闭关机确认弹窗。这个行为可在选项中关闭或调整延迟。

点击 `Power` 开关后，集成会先进入一个快速确认窗口，再回落到基线慢轮询：

- 基线轮询默认 10 秒
- 开机后会立即刷新，并以 1 秒频率确认最多 30 秒
- 关机后会立即刷新，并以 1 秒频率确认最多 45 秒
- 确认窗口内 `Power` 会锁定目标状态，避免 UI 先反弹再收敛

## 示例

<p align="center">
  <img src="./doc/image/image.png" alt="DangbeiLink 集成示例" width="900" />
</p>

<p align="center"><em>Home Assistant 中的 DangbeiLink 实体示例</em></p>

## 安装

### HACS

1. 打开 HACS。
2. 进入 `Integrations`。
3. 添加自定义仓库 `https://github.com/AlexShenzy/dangbei-link`，类别选择 `Integration`。
4. 搜索 `DangbeiLink` 并安装。
5. 重启 Home Assistant。

### 手动安装

把仓库中的 [`custom_components/dangbei_link`](./custom_components/dangbei_link) 整个目录复制到 Home Assistant 的 `config/custom_components/` 下：

```text
config/custom_components/
└── dangbei_link/
    ├── __init__.py
    ├── binary_sensor.py
    ├── brand/
    ├── button.py
    ├── camera.py
    ├── client.py
    ├── coordinators.py
    ├── config_flow.py
    ├── const.py
    ├── device_info.py
    ├── manifest.json
    ├── remote.py
    ├── translations/
    └── wake.py
```

然后重启 Home Assistant。

## 配置

在 Home Assistant 中依次进入：

`设置 -> 设备与服务 -> 添加集成 -> DangbeiLink`

配置流程会优先扫描局域网内的投影仪：

- 投影仪 mDNS 类型：`_db_controller._tcp.local.`
- 如果发现投影仪，可以直接从列表选择
- 如果没有发现，也可以选择手动输入 IP
- 投影仪需要处于开机状态，HA 才能通过 WebSocket 端口 `6689` 执行 112 握手

初始配置项：

| 字段 | 说明 |
| --- | --- |
| Discovered projector | 自动发现的投影仪；没有发现时选择手动输入 |
| Host / IP address | 手动输入的投影仪局域网 IP，例如 `192.168.8.195` |
| WebSocket port | 投影仪 WebSocket 端口，默认 `6689` |
| Projector MAC | 投影仪 Wi-Fi MAC，用于 BLE 唤醒；112 握手成功时自动填充，也可手动填写 |
| ESPHome wake device | 可选；选择一个已接入 HA 的 ESPHome 设备用于远程开机 |
| Action name to start broadcasting | 开始广播的 action 名，默认 `dangbei_adv_start` |
| Action name to stop broadcasting | 停止广播的 action 名，默认 `dangbei_adv_stop` |
| Variable name in the action that receives the MAC | action 中接收 MAC 的变量名，默认 `mac` |
| Broadcast duration | 广播持续时长（秒），默认 5 |
| Auto-confirm power-off dialog | 发送关机命令后是否自动补发一次 `ok` |
| Power-off confirm delay | 自动确认延迟，默认 1 秒 |

选项页还提供：

- `Online status poll interval`：投影仪和 ESPHome 唤醒设备状态的基线轮询周期，默认 10 秒，可调 5 到 60 秒
- 投影仪 MAC（`mac`，Wi-Fi MAC）、ESPHome 唤醒设备、开始/停止 action 名称、MAC 变量名和广播时长
- 高级覆盖字段：`device_id`、`toId`、`fromId`、`Message type`

说明：

- 新版本不再要求手动填写 `device_id`。配置流程会通过 112 握手自动读取。
- 如果投影仪 mDNS 信息不完整，仍可通过手动 IP 继续配置，但投影仪必须开机以完成 112 握手。

## 使用

### Lovelace 按钮

方向键、菜单键、音量键、侧边栏、找回遥控器、自动对焦、桌面模式、应用快开和截图请求都会暴露为独立的 `button.*` 实体，可以直接加到卡片中。

`camera.<projector>_screen_screenshot` 是按需截图实体：在仪表盘加入该实体后，HA 每次请求画面时会向投影仪发送 `Tool/111` 并显示返回的 JPEG。投影仪关机且 WebSocket 已断开时，Camera 会显示为不可用且不发起截图请求；设备恢复后会随在线状态轮询自动恢复可用。当前已验证的协议会让投影仪将图片临时上传到当贝云后返回 URL，因此图片下载不是纯局域网；请仅在你接受这一行为时使用截图实体。

### 可视化遥控器

推荐通过 HACS 安装 [Universal Remote Card](https://github.com/Nerwyn/universal-remote-card)，选择 `Generic Remote` 平台并绑定本集成创建的 `remote.*` 实体。它支持圆形方向盘、方向键长按连发和自定义快捷按钮，适合本集成的遥控命令模型。

可直接使用示例：[doc/universal-remote-card.yaml](./doc/universal-remote-card.yaml)。卡片的 `remote_id` 必须填写本集成创建的唯一 `remote.*` 实体（不是 `button.*`）；该实体的 `remote.send_command` 可接收下文列出的全部命令。粘贴前把示例中的 `remote.your_projector_remote` 与 `camera.your_projector_screen_screenshot` 替换为实际实体 ID，并按 [doc/dangbei-power-toggle-script.yaml](./doc/dangbei-power-toggle-script.yaml) 创建电源脚本、回填脚本的 `script.*` 实体 ID。此后电源键轻点时在关机状态开机、其他状态执行 `power_off`；长按始终执行 `remote.turn_off`。

配置完成后的示例效果：

![当贝投影遥控器卡片效果](./doc/image/universal-remote-card.png)

### 自动化发送按键

```yaml
service: remote.send_command
target:
  entity_id: remote.<your_projector_remote>
data:
  command:
    - home
    - down
    - ok
  delay_secs: 0.3
```

也支持直接传入单个命令字符串：

```yaml
service: remote.send_command
target:
  entity_id: remote.<your_projector_remote>
data:
  command: home
```

可用命令：

```text
up, down, left, right, ok, back, home, menu,
volume_up, volume_down, power_off,
side_menu, find_remote, screenshot, auto_focus,
launcher_mode_standard, launcher_mode_child, launcher_mode_elder,
open_bilibili, open_tencent_video
```

### 关机

```yaml
service: remote.turn_off
target:
  entity_id: remote.<your_projector_remote>
```

### 开机

开机需要先在集成选项中选择一台 ESPHome 唤醒设备：

```yaml
service: remote.turn_on
target:
  entity_id: remote.<your_projector_remote>
```

## 说明

### 开机限制

投影仪关机后 WebSocket 不在线，因此仅靠本集成本身无法通过网络开机。

如果需要远程开机，可在集成选项中选择一个已接入 HA 的 ESPHome 设备（一般是带 BLE 的 ESP32），通过其 `api.actions` 广播 BLE 唤醒包：

- ESPHome 设备需在 YAML 的 `api.actions` 中定义开始/停止两个 action（默认 `dangbei_adv_start` / `dangbei_adv_stop`），开始 action 接收一个 `mac` 字符串变量
- HA 通过 `remote.turn_on` 调用开始广播 action，并把投影仪 `mac`（Wi-Fi MAC）作为 `mac` 变量传入
- 广播持续配置的时长（默认 5 秒）后，HA 自动调用停止广播 action，让节点恢复 `bluetooth_proxy` 等正常功能
- action 名称、MAC 变量名、广播时长均可在集成选项中覆盖

可直接参考示例配置：[esphome/esp32-bt-proxy.yaml](./esphome/esp32-bt-proxy.yaml)。该配置基于 ESP32-S3，包含 `bluetooth_proxy`、BLE 广播 action 与 BLE server，节点名 `esp32-bt-proxy` 对应的 HA 服务为 `esphome.esp32_bt_proxy_dangbei_adv_start` / `esphome.esp32_bt_proxy_dangbei_adv_stop`。

使用示例前需要替换其中的占位符：

- `api.encryption.key`：用 `openssl rand -base64 32` 生成，并与 HA 中 ESPHome 设备的加密密钥保持一致
- `ota.password`、Wi-Fi fallback AP 密码：改为自建随机值
- `wifi_ssid` / `wifi_password`：引用 `secrets.yaml` 中的同名条目

### mDNS 与发现

当前涉及一个 mDNS 服务类型：

| 服务类型 | 发布方 | 用途 |
| --- | --- | --- |
| `_db_controller._tcp.local.` | 当贝投影仪 | HA 用于发现投影仪，并读取 mDNS TXT 中的基础设备信息 |

投影仪发现后，HA 会继续执行 112 WebSocket 握手。112 返回的数据会覆盖或补充 mDNS 信息，尤其是 `mac`。

### 抓包替换协议字段

如果默认 `toId` / `fromId` 无法控制设备，可以抓取官方 App 的 WebSocket 数据：

1. 用抓包工具监听投影仪 `6689` 端口流量。
2. 使用当贝官方遥控 App 连接投影仪并按任意按键。
3. 找到 `data.command.command == "Operation"` 的消息。
4. 记录其中的 `fromId`、`toId` 和 `data.toDeviceId`。
5. 到集成选项页填写高级覆盖字段。

建议抓包后退出官方 App，避免多个客户端同时占用同一会话身份。

### 协议示例

普通遥控命令：

```json
{
  "sn": "",
  "data": {
    "command": {
      "value": "<1~12>",
      "params": "",
      "command": "Operation",
      "from": 900
    },
    "toDeviceId": "<device_id>"
  },
  "toId": "<configured>",
  "fromId": "<configured>",
  "type": "<configured>"
}
```

`find_remote` 不是普通按键命令：当贝 D3X 官方 App 使用 `Tool / 101`（`params` 为空、`from: 900`）触发找回遥控器。

112 设备信息握手：

```json
{
  "sn": "",
  "data": {
    "command": {
      "value": "112",
      "params": "",
      "command": "Tool",
      "from": 900
    },
    "toDeviceId": ""
  },
  "toId": "",
  "fromId": "",
  "type": ""
}
```

### 协议探测工具

`tools/dangbei_probe.py` 用于逐项验证抓包发现的局域网协议。它每次运行都先执行 `Tool/112` 握手，并使用回包动态生成会话字段。默认会将每一条 WebSocket 请求与响应按 JSON 缩进格式打印到终端标准错误，方便直接核对协议；日志含临时会话字段、设备 ID 与截图 URL，仅应保存在本地私有终端。如不需要，追加 `--no-wire-log` 关闭。

先只确认连通性和查看可探测项目：

```bash
python3 tools/dangbei_probe.py --host 192.168.0.201 info
python3 tools/dangbei_probe.py --host 192.168.0.201 list

# 关闭原始 WebSocket 报文日志
python3 tools/dangbei_probe.py --host 192.168.0.201 --no-wire-log info
```

部分机型会在匿名 `112` 握手中返回空的 `formId`、`toId`、`sn`。脚本会自动采用集成的兼容默认会话字段继续探测；若控制指令没有生效，可从官方 App 的抓包中取**手机发往投影仪**那条消息的 `fromId`、`toId`、`sn`、`type` 重试：

```bash
python3 tools/dangbei_probe.py \
  --host 192.168.0.201 \
  --from-id '<fromId>' --to-id '<toId>' --sn '<sn>' --message-type '<type>' \
  run auto-focus --execute
```

`list` 会列出目前可验证的全部项目：基础遥控、相对音量、应用快开、应用列表、截图、投屏端点、桌面模式候选、自动校正候选，以及旧版明文绝对音量。预览不发送控制；每次加 `--execute` 只会发送一条，并等待回包：

```bash
python3 tools/dangbei_probe.py --host 192.168.0.201 run auto-focus --execute --wait 12
python3 tools/dangbei_probe.py --host 192.168.0.201 run auto-keystone-candidate --execute --wait 12

# 应用快开与已安装应用列表
python3 tools/dangbei_probe.py --host 192.168.0.201 run installed-apps --execute
python3 tools/dangbei_probe.py --host 192.168.0.201 run open-bilibili --execute
python3 tools/dangbei_probe.py --host 192.168.0.201 run open-tencent-video --execute

# 截图会上传至当贝云；107 是标准 / 少儿 / 长辈桌面模式切换，不是输入源切换
python3 tools/dangbei_probe.py --host 192.168.0.201 run screenshot-cloud --execute
python3 tools/dangbei_probe.py --host 192.168.0.201 run launcher-mode-status --execute
python3 tools/dangbei_probe.py --host 192.168.0.201 run launcher-mode-1 --execute
python3 tools/dangbei_probe.py --host 192.168.0.201 run launcher-mode-2 --execute
python3 tools/dangbei_probe.py --host 192.168.0.201 run launcher-mode-3 --execute

# 旧版明文协议的绝对音量候选；D3X 新固件可能不支持，也没有当前音量回读
python3 tools/dangbei_probe.py --host 192.168.0.201 absolute-volume --level 35 --execute
```

在 D3X（ROM 3.2.2.0）上，`Tool/103` 已现场验证为自动对焦。`Tool/104` 是抓包中与自动梯形校正操作同时出现的候选，但该机型不会返回 ACK，且尚未观察到实际校正效果；不要在集成中把它标为已验证功能。脚本只能确认传输与回包，画面校正是否真正完成仍应以现场画面为准。

当前抓包尚未发现“当前音量读取”、“当前应用专用的播放/暂停、快进、后退、上一集、下一集”或“HDMI / 内置系统输入源切换”的独立协议；工具不会猜测并发送未知命令。应用支持时，可先用 `remote-ok`、`remote-left`、`remote-right` 验证遥控键是否能间接控制播放。

## 开发与贡献

- 问题反馈：请通过 GitHub Issues 提交
- 贡献说明：见 [CONTRIBUTING.md](./CONTRIBUTING.md)
- 基础校验：仓库内置 `hassfest`、HACS 校验和轻量静态检查 workflow
- 本地 HA 语法检查：`python3 -m compileall custom_components/dangbei_link`

## 已测试机型

- 当贝 D5X Pro（`DBD5XPRO`）
- 当贝 D3X（`DBD3X`，ROM `3.2.2.0`）：自动对焦、截图、应用快开和桌面模式已验证

其它当贝机型理论上也可尝试，欢迎提交兼容性反馈。

## 致谢

本项目的实现参考了以下两个开源项目，在此向作者表示感谢：

- [jianglizi/ha-dangbei](https://github.com/jianglizi/ha-dangbei) —— 本集成的上游项目，参考了其集成结构、WebSocket 报文封装与遥控命令取值。
- [Live2000/Dangbei-LAN-Remote-HA](https://github.com/Live2000/Dangbei-LAN-Remote-HA) —— 主要参考了其投影仪截屏（screenshot）功能的实现。

## 许可证

MIT © 2026 AlexShenzy，基于 [jianglizi/ha-dangbei](https://github.com/jianglizi/ha-dangbei) 二次开发。
