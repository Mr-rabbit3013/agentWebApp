# -*- coding:utf-8 -*-
# Time:3/3/25
# Author:秋田
# FileName:cloud_engine_webdriver_tests_robot_websocket.py
# SoftWare:PyCharm
"""
WebSocket 版机器人脚本（非 pytest，请用 Python 直接运行）。

使用方式：
  1. 先启动 WebSocket 服务端：python test/wy_robot_websocket.py
  2. 再运行本脚本：python test/cloud_engine_automator_tests_robot_websocket.py
     PyCharm 请选择「Run」而非「pytest」运行配置。

环境变量（可选）：
  RPA_WS_URL / RPA_TARGET_ID
"""
from __future__ import annotations

import json
import os
import time

from engine_api.remote.remote_controller import invoke_native_method, called_remote_function
from engine_api.remote.remote_object import RemoteObject
from engine_api.automator.uiautomation import *  # noqa: F401,F403
from engine_core import finish_script, cloud_rpa_context
from engine_core.app import async_main_with_websocket
from engine_core.client_devices_manager import client_device_manager
from engine_core.logger import logger

WS_URL = os.environ.get("RPA_WS_URL", "ws://192.168.58.27:8765")
TARGET_ID = os.environ.get("RPA_TARGET_ID", "device_001")

APP_PKG = "com.uc108.mobile.gamecenter"
APP_ACTIVITY = ".ui.HallHomeActivity"


def switch_automator_robot() -> None:
    device_id = getattr(cloud_rpa_context, "current_devices_id", None)
    if not device_id:
        logger.warning("switch_automator_robot: 无 current_devices_id，跳过切换")
        return
    robot_clients = client_device_manager.engine_robot_clients.get(device_id) or {}
    for robot_type in robot_clients:
        if robot_type.endswith("automation"):
            client_device_manager.switch_engine_context_by_engine_id(robot_type)
            logger.info("已切换 automator 上下文: %s", robot_type)
            return
    logger.warning("switch_automator_robot: 未找到 automation 类型 robot")


def run_pyclip_function():
    result = invoke_native_method(
        packageName="auto_engine_client.ext_modules.pyperclip_model",
        className="ClipboardHandler",
        methodName="getClipboardText",
        parameterTypes=[],
        params=[],
    )
    print("getClipboardText 返回:", result)
    return result


class DemoRemoteObject(RemoteObject):

    def __init__(self):
        self.cls_name = "TestRemoteObject"
        self.package_name = "auto_engine_client.llm_tests.test_remote_api"
        super().__init__(self.package_name, self.cls_name)

    @called_remote_function
    def print_obj(self, world):
        return

    @called_remote_function
    def get_native_string(self):
        return


def run_remote_object():
    obj = DemoRemoteObject()
    obj.print_obj("this is message from cloud")
    print("get_native_string 返回:", obj.get_native_string())


def into_game():
    start_app("com.uc108.mobile.gamecenter", "")
    time.sleep(10)
    print("==============================已进入游戏==============================")
    my_ganme_ocr = find_selector_by_ocr("我的游戏")
    game_1 = my_ganme_ocr[0]
    click((int(game_1["rect"][2]), int(game_1["rect"][3]) - 20))
    print("==============================已点击我的游戏==============================")
    time.sleep(5)
    start_ocr = find_selector_by_ocr("开始玩")
    start_1 = start_ocr[0]
    click((int(start_1["rect"][2]), int(start_1["rect"][3]) - 20))
    print("==============================已点击开始玩==============================")
    return True


def run_invoke_native_method():
    print("\n" + "=" * 50)
    print("invoke_native_method 牌局流程")
    print("=" * 50)

    result = invoke_native_method(
        className="game_hall.game_entry_module",
        methodName="enter_game_hall",
        parameterTypes=["str"],
        params=["RFCX60B0LBN"],
    )
    print("enter_game_hall 返回:", result)
    time.sleep(1)

    result = invoke_native_method(
        className="game_hall.game_entry_module",
        methodName="bid_landlord",
        parameterTypes=["str", "str"],
        params=["pass", "RFCX60B0LBN"],
    )
    print("bid_landlord 返回:", result)
    time.sleep(12)

    result = invoke_native_method(
        className="game_hall.game_entry_module",
        methodName="enable_hosting",
        parameterTypes=["str"],
        params=["RFCX60B0LBN"],
    )
    print("enable_hosting 返回:", result)


def smoking_test():
    """建连成功后依次执行的冒烟流程。"""
    # run_pyclip_function()
    # run_remote_object()
    run_invoke_native_method()

    # into_game()
    # pc_ocr = find_selector_by_ocr("双扣")
    # print(pc_ocr)
    # game_3 = pc_ocr[1]
    # click((int(game_3["rect"][2]), int(game_3["rect"][3]) - 20))


if __name__ == "__main__":
    try:
        async_main_with_websocket(
            targetId=TARGET_ID,
            ws_url=WS_URL,
            logger_switch=True,
            role="robot",
        )
        switch_automator_robot()
        smoking_test()
    except BaseException as e:
        print(e)
    finally:
        finish_script(
            json.dumps(
                {
                    "SIRIUS": {
                        "completionProgress": 0,
                        "msg": "败了",
                        "taskStatus": False,
                    },
                }
            )
        )
