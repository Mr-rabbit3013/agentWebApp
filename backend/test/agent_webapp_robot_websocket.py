# -*- coding:utf-8 -*-
"""
AgentWebApp Robot 会话联调 WebSocket 服务端（非 pytest，请直接 python 运行）。

对接 backend/app/workers/device_ws_worker.py 五阶段状态机：
  enter_game_hall → notify_init_command_ready → apply_init_command → reversal → execute_scene_action

使用方式：
  1. 启动 Backend：uvicorn app.main:app --reload（默认 http://127.0.0.1:8000）
  2. 运行本脚本：python test/agent_webapp_robot_websocket.py
  3. 脚本启动 WS 监听后会自动 POST /api/v1/devices/register
  4. 在前端或 API 启动 robot-sessions 会话，观察本控制台 RPC / reversal 日志

环境变量（可选）：
  RPA_TARGET_ID          与 Backend RPA_TARGET_ID / worker --target-id 一致
  RPA_WS_PORT            WebSocket 监听端口，默认 8765
  ROBOT_GAME_DEVICE_ID   注册 extra.game_device_id，默认 MOCK-DEVICE-001
  AGENT_WEBAPP_REGISTER_URL  注册接口，默认 http://127.0.0.1:8000/api/v1/devices/register
  ROBOT_REVERSAL_DELAY_SEC   apply/action 后上抛 reversal 延迟，默认 0.8
"""
from __future__ import annotations

import gc
import json
import os
import sys
import time
import urllib.error
import urllib.request
from urllib.parse import urlparse

_script_dir = os.path.dirname(os.path.abspath(__file__))
_backend_root = os.path.abspath(os.path.join(_script_dir, ".."))
if _backend_root not in sys.path:
    sys.path.insert(0, _backend_root)
_sdk_dir = os.path.join(_script_dir, "DesktopClientSdk")
if os.path.isdir(_sdk_dir) and _sdk_dir not in sys.path:
    sys.path.insert(0, _sdk_dir)
if _script_dir not in sys.path:
    sys.path.insert(0, _script_dir)

from auto_engine_client.logger import _initialize_logger

_initialize_logger(encrypt_enabled=True)

from auto_engine_client.clients.callback.iengine_remote_status_callback import EngineRemoteStatusCallback
from auto_engine_client.cloud_engine_config import CloudEngineConfig
from auto_engine_client.cloud_engine_context import CloudEngineContext, logger
from auto_engine_client.cloud_engine_core import CloudEngineCore
from auto_engine_client.communications.websocket_comm_adapter import WebSocketCommunicationAdapter
from auto_engine_client.listeners.robot_channel_status_listener import RobotConnectionStatusListener
from auto_engine_client.listeners.robot_task_status_listener import RpaTaskStatusCallback
from auto_engine_client.models.activity_robot_model import ActivityRobotModel
from auto_engine_client.models.robot_client_model import RobotClientModel

from game_hall.game_entry_module import configure_session_mock

MSG_WATCH_DOG = 9100012
DEF_WATCH_DOG_MAX_TIME = 100000
MAX_MEMORY_MB = 2048
MEMORY_MONITOR_ENABLED = True


def _env(name: str, default: str = "") -> str:
    return (os.environ.get(name) or default).strip()


def _get_memory_usage_mb() -> float:
    try:
        if sys.platform == "linux":
            with open("/proc/self/status", "r") as f:
                for line in f:
                    if line.startswith("VmRSS:"):
                        return int(line.split()[1]) / 1024
        elif sys.platform == "darwin":
            import resource

            return resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024
        try:
            import psutil

            return psutil.Process(os.getpid()).memory_info().rss / 1024 / 1024
        except ImportError:
            return 0.0
    except Exception:
        return 0.0


def _force_gc() -> None:
    try:
        collected = gc.collect()
        if collected > 0:
            logger.debug("垃圾回收释放了 %s 个对象", collected)
    except Exception as exc:
        logger.warning("垃圾回收失败: %s", exc)


def _check_memory_usage(stage: str) -> None:
    if not MEMORY_MONITOR_ENABLED:
        return
    try:
        mem_usage = _get_memory_usage_mb()
        logger.info(
            "💾 [%s] 当前内存使用: %.1fMB / %dMB (%.1f%%)",
            stage,
            mem_usage,
            MAX_MEMORY_MB,
            mem_usage / MAX_MEMORY_MB * 100,
        )
        if mem_usage > MAX_MEMORY_MB * 0.8:
            logger.warning("⚠️  内存使用率超过80%%，触发垃圾回收")
            _force_gc()
            time.sleep(0.2)
    except Exception as exc:
        logger.debug("内存检查失败: %s", exc)


class AgentWebAppRobotConfig:
    """WebSocket Robot Mock 配置（可通过环境变量覆盖）。"""

    ws_host = "0.0.0.0"
    ws_port = int(_env("RPA_WS_PORT", "8765") or "8765")
    robot_target_id = _env("RPA_TARGET_ID", "robot_target_id") or "robot_target_id"
    user_client_id = _env("ROBOT_USER_CLIENT_ID", "user_baec8512_user") or "user_baec8512_user"
    auto_mm_target_id = _env("ROBOT_AUTO_MM_TARGET_ID", "AutoMM_0a3100a700ea63a138a4") or "AutoMM_0a3100a700ea63a138a4"
    config_id = _env("ROBOT_CONFIG_ID", "97ab99413570e0887b8474f3aeb6c587") or "97ab99413570e0887b8474f3aeb6c587"
    rpc_share_key = _env("ROBOT_RPC_SHARE_KEY", "")
    register_on_startup = _env("ROBOT_REGISTER_ON_STARTUP", "1") not in ("0", "false", "False")
    agent_webapp_register_url = (
        _env("AGENT_WEBAPP_REGISTER_URL", "http://127.0.0.1:8000/api/v1/devices/register")
        or "http://127.0.0.1:8000/api/v1/devices/register"
    )
    register_client_host = _env("ROBOT_REGISTER_HOST", "127.0.0.1") or "127.0.0.1"
    device_id = _env("ROBOT_DEVICE_ID", "")
    device_name = _env("ROBOT_DEVICE_NAME", "")
    game_device_id = _env("ROBOT_GAME_DEVICE_ID", "MOCK-DEVICE-001") or "MOCK-DEVICE-001"
    reversal_delay_sec = float(_env("ROBOT_REVERSAL_DELAY_SEC", "0.8") or "0.8")

    @property
    def server_uri(self) -> str:
        return f"ws://{self.ws_host}:{self.ws_port}"


def _parse_ws_port(server_uri: str) -> int:
    normalized = server_uri.replace("ws://", "http://", 1).replace("wss://", "https://", 1)
    parsed = urlparse(normalized)
    if parsed.port:
        return parsed.port
    return 443 if parsed.scheme == "https" else 8765


def _log_rpc_endpoints() -> None:
    logger.info("📦 已加载 game_hall RPC Mock（Worker invoke_native_method 入口会打印 [RPC] 日志）")
    for name in (
        "game_hall.game_entry_module.enter_game_hall",
        "game_hall.game_entry_module.ready_game",
        "game_hall.game_entry_module.notify_init_command_ready",
        "game_hall.game_entry_module.apply_init_command",
        "game_hall.game_entry_module.execute_scene_action",
    ):
        logger.info("  · %s", name)
    logger.info("  · reversal: common_user_reversal_control / EVENT_GAME_TURN_START")


def register_device_to_agent_webapp(config: AgentWebAppRobotConfig) -> bool:
    """向 AgentWebApp POST /api/v1/devices/register，触发 device_ws_manager 拉起 worker。"""
    if not config.register_on_startup:
        logger.info("已跳过 AgentWebApp 设备注册（ROBOT_REGISTER_ON_STARTUP=0）")
        return False

    port = config.ws_port or _parse_ws_port(config.server_uri)
    client_host = config.register_client_host or "127.0.0.1"
    device_id = config.device_id or config.robot_target_id
    device_name = config.device_name or f"Robot Mock {device_id}"
    ws_url = f"ws://{client_host}:{port}"

    payload = {
        "device_id": device_id,
        "device_name": device_name,
        "ip": client_host,
        "port": port,
        "ws_url": ws_url,
        "target_id": config.robot_target_id,
        "extra": {
            "source": "agent_webapp_robot_websocket.py",
            "game_device_id": config.game_device_id,
            "simulated": False,
        },
    }

    logger.info(
        "向 AgentWebApp 注册设备: url=%s device_id=%s ws_url=%s target_id=%s game_device_id=%s",
        config.agent_webapp_register_url,
        device_id,
        ws_url,
        config.robot_target_id,
        config.game_device_id,
    )

    req = urllib.request.Request(
        config.agent_webapp_register_url,
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=15) as resp:
            body = json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        err_body = exc.read().decode("utf-8", errors="replace")
        logger.error("AgentWebApp 设备注册失败 HTTP %s: %s", exc.code, err_body)
        return False
    except urllib.error.URLError as exc:
        logger.error("AgentWebApp 设备注册请求失败: %s", exc.reason)
        return False
    except Exception as exc:
        logger.error("AgentWebApp 设备注册异常: %s", exc)
        return False

    ws_connected = body.get("ws_connected")
    logger.info(
        "AgentWebApp 设备注册成功: %s ws_connected=%s",
        body.get("message", ""),
        ws_connected,
    )
    device = body.get("device") or {}
    if device:
        logger.info(
            "注册设备状态: status=%s connection_status=%s",
            device.get("status"),
            device.get("connection_status"),
        )
    return bool(ws_connected)


robot_config = AgentWebAppRobotConfig()


if __name__ == "__main__":
    try:
        configure_session_mock(reversal_delay_sec=robot_config.reversal_delay_sec)
        _log_rpc_endpoints()
        _check_memory_usage("启动前")

        logger.info("📋 阶段1: 初始化云引擎配置（WebSocket）...")
        cloud_engine_cfg = CloudEngineConfig()
        cloud_engine_cfg.access_key_id = ""
        cloud_engine_cfg.access_key_secret = ""
        cloud_engine_cfg.access_token = ""
        cloud_engine_cfg.bucket_name = ""
        cloud_engine_cfg.device_token = robot_config.robot_target_id
        cloud_engine_cfg.user_token = robot_config.user_client_id
        cloud_engine_cfg.function_invoker_cls_list = []
        cloud_engine_cfg.instance_id = ""
        cloud_engine_cfg.is_self_check_off = False
        cloud_engine_cfg.oss_endpoint = ""
        cloud_engine_cfg.region_id = ""
        cloud_engine_cfg.rpc_share_key = robot_config.rpc_share_key
        cloud_engine_cfg.run_mode = "LOCAL"
        cloud_engine_cfg.server_uri = robot_config.server_uri
        cloud_engine_cfg.verify_sign_enable = bool(robot_config.rpc_share_key)
        _force_gc()
        _check_memory_usage("配置初始化后")
        time.sleep(0.3)

        logger.info("🔧 阶段2: 创建引擎核心...")
        engine_core = CloudEngineCore()
        context = None
        _force_gc()
        _check_memory_usage("引擎核心创建后")
        time.sleep(0.3)

        logger.info("🔗 阶段3: 定义回调类...")

        class ITaskStatusCallback(RpaTaskStatusCallback):
            def on_finish_task(self, result: str):
                logger.info("结束任务")
                engine_core.destroy_cloud_engine_runtime(context)

            def on_start_task(self):
                logger.info("开始任务")

        class EngineStatusCallback(EngineRemoteStatusCallback):
            def register_cloud_rpa_complete(self, robot_client_model: RobotClientModel):
                logger.info("云上执行器注册开始（WebSocket）")
                task_input = "{}"
                engine_core.register_task_status_listener(ITaskStatusCallback())
                engine_core.start_communication_with_cloud(engine_core.cloud_engine_context, task_input)
                engine_core.notify_robot_active(robot_config.robot_target_id)

            def register_cloud_rpa_failed(self):
                logger.error("云上执行器创建失败")

            def on_cloud_process_destroy(self):
                logger.info("云上执行器已经销毁")

        class MyRobotConnectionStatusListener(RobotConnectionStatusListener):
            def connect(self, context: CloudEngineContext):
                logger.info("已连接到 WebSocket 服务器")
                engine_core.create_cloud_engine_runtime(robot_config.config_id, EngineStatusCallback())

                class RobotId:
                    role = "robot"
                    device_id = ""

                robot_context = RobotId()
                robot_context.device_id = robot_config.robot_target_id
                model = ActivityRobotModel()
                model.init(robot_context)
                WebSocketCommunicationAdapter.get_instance().publish_message(
                    from_client=(
                        f"TP_CHAT_RPA_TASK_CMD/p2p/GID_CHAT_RPA_TASK_CMD@@@{robot_config.user_client_id}"
                    ),
                    to_client=(
                        f"TP_CHAT_RPA_TASK_CMD/p2p/GID_CHAT_RPA_TASK_CMD@@@{robot_config.auto_mm_target_id}"
                    ),
                    proto_model=model,
                )
                logger.info("📢 已通过 WebSocket 发送机器人活动通知")

            def disconnected(self):
                logger.warning("与 WebSocket 服务器断开连接")

            def connect_failed(self, exception: str):
                logger.error("WebSocket 连接失败: %s", exception)

        _force_gc()
        _check_memory_usage("回调类定义后")
        time.sleep(0.3)

        logger.info("🚀 阶段4: 初始化云引擎（WebSocket 通道）...")
        callback = MyRobotConnectionStatusListener()
        engine_core.init_cloud_engine(config=cloud_engine_cfg, callback=callback)
        _force_gc()
        _check_memory_usage("云引擎初始化后")
        time.sleep(0.3)

        logger.info("📝 阶段5: 注册任务监听器...")
        engine_core.register_task_status_listener(ITaskStatusCallback())
        _force_gc()
        _check_memory_usage("任务监听器注册后")

        logger.info("🎉 WebSocket Robot Mock 初始化完成，等待 Worker 会话 RPC...")
        _check_memory_usage("启动完成")

        logger.info("📡 阶段6: 向 AgentWebApp 注册设备（触发 device_ws_manager.connect）...")
        register_device_to_agent_webapp(robot_config)

        engine_core.wait_until_shutdown()
    except MemoryError as exc:
        logger.error("❌ 内存不足，机器人初始化失败: %s", exc)
        _force_gc()
        raise
    except Exception as exc:
        logger.error("❌ 机器人初始化失败: %s", exc)
        import traceback

        traceback.print_exc()
        _force_gc()
        raise
