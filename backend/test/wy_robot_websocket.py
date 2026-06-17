# -*- coding:utf-8 -*-
# Time:3/31/25 AM10:05
# Author:秋田
# FileName:wy_robot_websocket.py
# SoftWare:PyCharm
"""
WebSocket 服务端版机器人启动脚本（配置写死在代码中，参考 wy_robot_mq.py）

牌局会话 RPC 实现在 backend/game_hall/game_entry_module.py。
控制台 Enter 可 mock 上抛 EVENT_GAME_TURN_START（common_user_reversal_control）。
"""
from __future__ import annotations

import os
import sys

# 确保 backend 根目录在 path 中，供 game_hall RPC 模块加载
_script_dir = os.path.dirname(os.path.abspath(__file__))
_backend_root = os.path.abspath(os.path.join(_script_dir, ".."))
if _backend_root not in sys.path:
    sys.path.insert(0, _backend_root)
_sdk_dir = os.path.join(_script_dir, "DesktopClientSdk")
if os.path.isdir(_sdk_dir) and _sdk_dir not in sys.path:
    sys.path.insert(0, _sdk_dir)
if _script_dir not in sys.path:
    sys.path.insert(0, _script_dir)

import gc
import json
import threading
import time
import urllib.error
import urllib.request
import uuid
from typing import Any, Dict
from urllib.parse import urlparse

from auto_engine_client.logger import _initialize_logger

_initialize_logger(encrypt_enabled=True)

from auto_engine_client.clients.callback.iengine_remote_status_callback import EngineRemoteStatusCallback
from auto_engine_client.cloud_engine_config import CloudEngineConfig
from auto_engine_client.cloud_engine_context import CloudEngineContext, logger
from auto_engine_client.cloud_engine_core import CloudEngineCore
from auto_engine_client.communications.websocket_comm_adapter import WebSocketCommunicationAdapter
from auto_engine_client.listeners.robot_channel_status_listener import RobotConnectionStatusListener
from auto_engine_client.listeners.robot_task_status_listener import RpaTaskStatusCallback
from auto_engine_client.models.action_event_model import ActionEventModel
from auto_engine_client.models.activity_robot_model import ActivityRobotModel
from auto_engine_client.models.robot_client_model import RobotClientModel

METHOD_COMMON_USER_REVERSAL_CONTROL = "common_user_reversal_control"
VIEW_ID_REVERSAL_CONTROL = "reversal_control"
EVENT_GAME_TURN_START = "EVENT_GAME_TURN_START"
EVENT_GAME_OVER = "EVENT_GAME_OVER"

MSG_WATCH_DOG = 9100012
DEF_WATCH_DOG_MAX_TIME = 100000
MAX_MEMORY_MB = 2048
MEMORY_MONITOR_ENABLED = True


def _get_memory_usage_mb():
    """获取当前进程内存使用量（MB）"""
    try:
        if sys.platform == "linux":
            with open("/proc/self/status", "r") as f:
                for line in f:
                    if line.startswith("VmRSS:"):
                        return int(line.split()[1]) / 1024
        elif sys.platform == "darwin":
            import resource

            usage = resource.getrusage(resource.RUSAGE_SELF)
            return usage.ru_maxrss / 1024
        else:
            try:
                import psutil

                process = psutil.Process(os.getpid())
                return process.memory_info().rss / 1024 / 1024
            except ImportError:
                return 0
    except Exception:
        return 0


def _force_gc():
    try:
        collected = gc.collect()
        if collected > 0:
            logger.debug(f"垃圾回收释放了 {collected} 个对象")
    except Exception as e:
        logger.warning(f"垃圾回收失败: {e}")


def _check_memory_usage(stage: str):
    if not MEMORY_MONITOR_ENABLED:
        return
    try:
        mem_usage = _get_memory_usage_mb()
        logger.info(
            f"💾 [{stage}] 当前内存使用: {mem_usage:.1f}MB / {MAX_MEMORY_MB}MB ({mem_usage/MAX_MEMORY_MB*100:.1f}%)"
        )
        if mem_usage > MAX_MEMORY_MB * 0.8:
            logger.warning("⚠️  内存使用率超过80%，触发垃圾回收")
            _force_gc()
            time.sleep(0.2)
        if mem_usage > MAX_MEMORY_MB * 0.95:
            logger.error(f"🚨 内存使用率超过95%！当前: {mem_usage:.1f}MB，可能面临 OOM 风险")
    except Exception as e:
        logger.debug(f"内存检查失败: {e}")


class WyRobotWebSocketConfig(object):
    """WebSocket 服务端配置（写死，参考 wy_robot_mq.py 的 WyRobotConfig）"""
    server_uri = "ws://0.0.0.0:8765"  # 监听地址
    robot_target_id = "robot_target_id"  # 机器人目标 ID
    user_client_id = "user_baec8512_user"  # 用户客户端 ID
    auto_mm_target_id = "AutoMM_0a3100a700ea63a138a4"  # AutoMM 目标 ID
    config_id = "97ab99413570e0887b8474f3aeb6c587"  # 配置 ID
    rpc_share_key = ""  # RPC 共享密钥（可选）
    # AgentWebApp 设备注册（POST /api/v1/devices/register）
    register_on_startup = True
    agent_webapp_register_url = "http://127.0.0.1:8000/api/v1/devices/register"
    agent_webapp_mock_enter_url = "http://127.0.0.1:8000/api/v1/robot-sessions/mock/enter-test-match"
    mock_enter_on_register = True
    mock_scenario_id = ""  # 空则使用 Backend 默认/最新测试场景
    mock_robot_role_id = "0"
    mock_session_id = "mock-default"  # 相同 sessionID 的机器人归入同一 mock 测试组
    register_client_host = "127.0.0.1"  # 后端 worker 连接地址（监听 0.0.0.0 时用 127.0.0.1）
    device_id = ""  # 空则使用 robot_target_id
    device_name = ""  # 空则自动生成
    game_device_id = "MOCK-DEVICE-001"
    # 控制台 mock reversal（Enter 上抛 EVENT_GAME_TURN_START）
    mock_stdin_listener = True
    mock_turn_screenshot_path = "/files/xxx.png"


def _parse_ws_port(server_uri: str) -> int:
    normalized = server_uri.replace("ws://", "http://", 1).replace("wss://", "https://", 1)
    parsed = urlparse(normalized)
    if parsed.port:
        return parsed.port
    return 443 if parsed.scheme == "https" else 8765


def register_device_to_agent_webapp(config: WyRobotWebSocketConfig) -> bool:
    """
    向 AgentWebApp 注册本机 WebSocket 服务，便于平台侧拉起 worker 建连。
    见 backend/docs/device-register-README.md
    """
    if not config.register_on_startup:
        logger.info("已跳过 AgentWebApp 设备注册（register_on_startup=False）")
        return False

    port = _parse_ws_port(config.server_uri)
    client_host = config.register_client_host or "127.0.0.1"
    device_id = (config.device_id or "").strip() or config.robot_target_id
    device_name = (config.device_name or "").strip() or f"Robot {device_id}"
    ws_url = f"ws://{client_host}:{port}"

    payload = {
        "device_id": device_id,
        "device_name": device_name,
        "ip": client_host,
        "port": port,
        "ws_url": ws_url,
        "target_id": config.robot_target_id,
        "extra": {
            "source": "wy_robot_websocket.py",
            "game_device_id": config.game_device_id or "MOCK-DEVICE-001",
        },
    }

    logger.info(
        "向 AgentWebApp 注册设备: url=%s device_id=%s ws_url=%s target_id=%s",
        config.agent_webapp_register_url,
        device_id,
        ws_url,
        config.robot_target_id,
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


def start_mock_test_match_after_register(config: WyRobotWebSocketConfig, device_id: str) -> bool:
    """注册成功后调用 Backend mock/enter-test-match，进入造牌 + 打牌会话链路。"""
    if not config.mock_enter_on_register:
        logger.info("已跳过 mock 测试局启动（mock_enter_on_register=False）")
        return False

    payload: dict = {
        "device_id": device_id,
        "robot_role_id": config.mock_robot_role_id or "0",
        "game_device_id": config.game_device_id or "MOCK-DEVICE-001",
        "trigger_make_deal": True,
        "reconnect_worker": False,
        "sessionID": (config.mock_session_id or "mock-default").strip(),
    }
    if (config.mock_scenario_id or "").strip():
        payload["scenario_id"] = config.mock_scenario_id.strip()

    logger.info(
        "启动 mock 测试局: url=%s device_id=%s scenario_id=%s sessionID=%s",
        config.agent_webapp_mock_enter_url,
        device_id,
        payload.get("scenario_id") or "(default)",
        payload.get("sessionID"),
    )

    req = urllib.request.Request(
        config.agent_webapp_mock_enter_url,
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=60) as resp:
            body = json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        err_body = exc.read().decode("utf-8", errors="replace")
        logger.error("mock 测试局启动失败 HTTP %s: %s", exc.code, err_body)
        return False
    except urllib.error.URLError as exc:
        logger.error("mock 测试局请求失败: %s", exc.reason)
        return False
    except Exception as exc:
        logger.error("mock 测试局启动异常: %s", exc)
        return False

    code = int(body.get("code") or -1)
    data = body.get("data") or {}
    if code != 0:
        logger.error("mock 测试局启动失败: code=%s message=%s", code, body.get("message"))
        return False

    if data.get("grouped_only"):
        test_group = data.get("test_group") or {}
        logger.info(
            "mock 测试局已入组，等待满桌: sessionID=%s role_id=%s member_count=%s/%s",
            test_group.get("mock_session_id"),
            test_group.get("role_id"),
            test_group.get("member_count"),
            test_group.get("role_count"),
        )
        return True

    logger.info(
        "mock 测试局已启动 session_id=%s scenario_id=%s phase=%s make_deal=%s worker_reconnected=%s",
        data.get("session_id"),
        data.get("scenario_id"),
        data.get("phase"),
        (data.get("make_deal") or {}).get("success"),
        data.get("worker_reconnected"),
    )
    return True


def _build_reversal_action_event(params: Dict[str, Any]) -> ActionEventModel:
    event = ActionEventModel()
    event.data.methodName = METHOD_COMMON_USER_REVERSAL_CONTROL
    event.data.params = params
    seed = f"{METHOD_COMMON_USER_REVERSAL_CONTROL}:{json.dumps(params, ensure_ascii=False, sort_keys=True)}"
    try:
        from auto_engine_client.utils import generate_plugin_code_hash

        event.actionId = generate_plugin_code_hash(seed)
    except Exception:
        event.actionId = uuid.uuid4().hex
    return event


def _mock_screenshot_url(config: WyRobotWebSocketConfig) -> str:
    port = _parse_ws_port(config.server_uri)
    host = config.register_client_host or "127.0.0.1"
    path = (config.mock_turn_screenshot_path or "/files/xxx.png").strip()
    if not path.startswith("/"):
        path = f"/{path}"
    return f"ws://{host}:{port}{path}"


def mock_publish_reversal(
    config: WyRobotWebSocketConfig,
    *,
    res_id: str,
    text: str | dict[str, Any],
    robot_id: str = "",
) -> bool:
    """Mock：上抛 common_user_reversal_control 到已连接 Worker。"""
    text_str = text if isinstance(text, str) else json.dumps(text, ensure_ascii=False)
    params: Dict[str, Any] = {
        "viewId": VIEW_ID_REVERSAL_CONTROL,
        "resId": res_id,
        "text": text_str,
    }
    rid = (robot_id or config.robot_target_id or "").strip()
    if rid:
        params["robotId"] = rid

    adapter = WebSocketCommunicationAdapter.get_instance()
    if not adapter.is_connected():
        logger.warning("[mock reversal] WebSocket 无客户端连接，跳过上抛 resId=%s", res_id)
        return False

    event = _build_reversal_action_event(params)
    from_client = f"TP_CHAT_RPA_TASK_CMD/p2p/GID_CHAT_RPA_TASK_CMD@@@{config.user_client_id}"
    adapter.publish_message(from_client=from_client, to_client="", proto_model=event)
    logger.info("[mock reversal] 已上抛 resId=%s text=%s", res_id, text_str[:200])
    return True


def mock_publish_game_turn_start(config: WyRobotWebSocketConfig) -> bool:
    """Mock：轮到我出牌 EVENT_GAME_TURN_START。"""
    payload = {
        "event_type": EVENT_GAME_TURN_START,
        "cards": ["3", "4", "5", "K", "A", "2", "L", "B"],
        "screenshot_url": _mock_screenshot_url(config),
        "error": None,
    }
    return mock_publish_reversal(
        config,
        res_id=EVENT_GAME_TURN_START,
        text=json.dumps(payload, ensure_ascii=False),
    )


def mock_publish_game_over(config: WyRobotWebSocketConfig) -> bool:
    payload = {
        "event_type": EVENT_GAME_OVER,
        "cards": [],
        "screenshot_url": _mock_screenshot_url(config),
        "error": None,
    }
    return mock_publish_reversal(
        config,
        res_id=EVENT_GAME_OVER,
        text=json.dumps(payload, ensure_ascii=False),
    )


def _stdin_reversal_listener_loop(config: WyRobotWebSocketConfig) -> None:
    """后台线程：监听控制台输入，触发 mock reversal 上抛。"""
    logger.info(
        "⌨️  reversal mock 监听已启动：Enter/t=EVENT_GAME_TURN_START, o=EVENT_GAME_OVER, q=退出监听"
    )
    while True:
        try:
            line = input().strip().lower()
        except EOFError:
            logger.info("⌨️  reversal mock 监听结束（stdin EOF）")
            break
        except Exception as exc:
            logger.warning("⌨️  reversal mock 输入异常: %s", exc)
            continue

        if line in ("q", "quit", "exit"):
            logger.info("⌨️  reversal mock 监听已退出")
            break
        if line in ("", "t", "turn", "start"):
            mock_publish_game_turn_start(config)
        elif line in ("o", "over"):
            mock_publish_game_over(config)
        else:
            logger.info("⌨️  未知命令 %r，可用: Enter/t=出牌, o=结束, q=退出", line)


def start_reversal_stdin_listener(config: WyRobotWebSocketConfig) -> None:
    if not config.mock_stdin_listener:
        return
    thread = threading.Thread(
        target=_stdin_reversal_listener_loop,
        args=(config,),
        daemon=True,
        name="wy-robot-reversal-stdin",
    )
    thread.start()


wy_robot_ws_config = WyRobotWebSocketConfig()


if __name__ == "__main__":
    try:
        _check_memory_usage("启动前")

        logger.info("📋 阶段1: 初始化云引擎配置（WebSocket）...")
        cloud_engine_cfg = CloudEngineConfig()
        cloud_engine_cfg.access_key_id = ""
        cloud_engine_cfg.access_key_secret = ""
        cloud_engine_cfg.access_token = ""
        cloud_engine_cfg.bucket_name = ""
        cloud_engine_cfg.device_token = wy_robot_ws_config.robot_target_id
        cloud_engine_cfg.user_token = wy_robot_ws_config.user_client_id
        cloud_engine_cfg.function_invoker_cls_list = []
        cloud_engine_cfg.instance_id = ""
        cloud_engine_cfg.is_self_check_off = False
        cloud_engine_cfg.oss_endpoint = ""
        cloud_engine_cfg.region_id = ""
        cloud_engine_cfg.rpc_share_key = wy_robot_ws_config.rpc_share_key
        cloud_engine_cfg.run_mode = "LOCAL"
        cloud_engine_cfg.server_uri = wy_robot_ws_config.server_uri
        cloud_engine_cfg.verify_sign_enable = bool(wy_robot_ws_config.rpc_share_key)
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
                engine_core.notify_robot_active(wy_robot_ws_config.robot_target_id)

            def register_cloud_rpa_failed(self):
                logger.error("云上执行器创建失败")

            def on_cloud_process_destroy(self):
                logger.info("云上执行器已经销毁")

        class MyRobotConnectionStatusListener(RobotConnectionStatusListener):
            def connect(self, context: CloudEngineContext):
                logger.info("已连接到 WebSocket 服务器")
                engine_core.create_cloud_engine_runtime(wy_robot_ws_config.config_id, EngineStatusCallback())

                class RobotId:
                    role = "robot"
                    device_id = ""

                robot_context = RobotId()
                robot_context.device_id = wy_robot_ws_config.robot_target_id
                model = ActivityRobotModel()
                model.init(robot_context)
                WebSocketCommunicationAdapter.get_instance().publish_message(
                    from_client=f"TP_CHAT_RPA_TASK_CMD/p2p/GID_CHAT_RPA_TASK_CMD@@@{wy_robot_ws_config.user_client_id}",
                    to_client=f"TP_CHAT_RPA_TASK_CMD/p2p/GID_CHAT_RPA_TASK_CMD@@@{wy_robot_ws_config.auto_mm_target_id}",
                    proto_model=model,
                )
                logger.info("📢 已通过 WebSocket 发送机器人活动通知")

            def disconnected(self):
                logger.warning("与 WebSocket 服务器断开连接")

            def connect_failed(self, exception: str):
                logger.error(f"WebSocket 连接失败: {exception}")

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

        logger.info("🎉 WebSocket 机器人初始化完成，等待任务...")
        _check_memory_usage("启动完成")

        logger.info("📡 阶段6: 向 AgentWebApp 注册设备...")
        registered_device_id = (wy_robot_ws_config.device_id or "").strip() or wy_robot_ws_config.robot_target_id
        if register_device_to_agent_webapp(wy_robot_ws_config):
            time.sleep(0.8)
            start_mock_test_match_after_register(wy_robot_ws_config, registered_device_id)

        start_reversal_stdin_listener(wy_robot_ws_config)

        # 主线程保活：阻塞直到收到退出信号
        engine_core.wait_until_shutdown()
    except MemoryError as e:
        logger.error(f"❌ 内存不足，机器人初始化失败: {str(e)}")
        _force_gc()
        _check_memory_usage("内存错误后")
        raise
    except Exception as e:
        logger.error(f"❌ 机器人初始化失败: {str(e)}")
        import traceback

        traceback.print_exc()
        _force_gc()
        raise
