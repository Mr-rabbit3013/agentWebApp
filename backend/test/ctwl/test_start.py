#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
发牌配置接口测试脚本（Python 版，对应 testStart.js）

接口：POST /api/makedeal/start
用途：向发牌服务写入 Chair0/1/2、底牌、Total 等配置，用于自动化测试前的牌局初始化。

运行方式（在 backend 目录下）：
  python3 test/ctwl/test_start.py
  python3 test/ctwl/test_start.py --url http://127.0.0.1:5000/api/makedeal/start

环境变量：
  MAKE_DEAL_API_URL  覆盖默认 API 地址
"""

from __future__ import annotations

import argparse
import copy
import json
import os
import sys
from typing import Any

import httpx

# 默认与 testStart.js 一致，可用 --url 或环境变量覆盖
DEFAULT_API_URL = "http://192.168.102.53:5000/api/makedeal/start"

_pass_count = 0
_fail_count = 0


def get_valid_deal_payload() -> dict[str, Any]:
    """构造一份合规的发牌配置（与 JS 版 getValidDealPayload 相同）。"""
    return {
        # 三家的手牌，牌号用 | 分隔（内部编码，非 Card_* 枚举）
        # 三人局 Chair1/Chair2 与机器人 1/2 对坐倒序（服务端座位约定）
        "Chair0": "1|14|27|2|15|28|3|16|29|4|17|30|5|11|12|49|0",
        "Chair1": "9|22|35|10|23|36|24|37|50|25|38|51|40|39|19|42|46",
        "Chair2": "18|31|44|6|32|45|7|33|20|8|21|34|48|26|41|47|43",
        # 底牌（地主阶段未分配前的 3 张）
        "Bottom": "13|52|53",
        # 全桌 54 张牌的并集，顺序/内容须与各 Chair + Bottom 一致
        "Total": (
            "1|9|18|14|22|31|27|35|44|2|10|6|15|23|32|28|36|45|3|24|7|16|37|33|29|50|20|"
            "4|25|8|17|38|21|30|51|34|5|40|48|11|39|26|12|19|41|49|42|47|46|0|43|13|52|53"
        ),
        "RazzValue": 12,  # 癞子/级牌相关配置（按业务约定）
        "Banker": 1,      # 庄家座位编号
    }


def assert_check(condition: bool, message: str) -> None:
    """极简断言：打印通过/失败并计数。"""
    global _pass_count, _fail_count
    if condition:
        _pass_count += 1
        print(f"✅ [通过] {message}")
    else:
        _fail_count += 1
        print(f"❌ [失败] {message}", file=sys.stderr)


def post_make_deal_start(api_url: str, payload: dict[str, Any]) -> dict[str, Any]:
    """POST 发牌配置，返回 JSON 响应体。"""
    with httpx.Client(timeout=30.0) as client:
        response = client.post(
            api_url,
            headers={"Content-Type": "application/json"},
            json=payload,
        )
        response.raise_for_status()
        data = response.json()
        if not isinstance(data, dict):
            raise ValueError(f"响应不是 JSON 对象: {data!r}")
        return data


def run_tests(api_url: str) -> int:
    """执行与 testStart.js 相同的 5 组用例。返回进程退出码（0=全部通过）。"""
    global _pass_count, _fail_count
    _pass_count = 0
    _fail_count = 0

    print("--- 开始发牌配置接口测试 ---")
    print(f"API: {api_url}\n")

    # 测试 1：正常场景
    res1 = post_make_deal_start(api_url, get_valid_deal_payload())
    assert_check(res1.get("success") is True, "正常场景: 应返回 success: true")
    assert_check(
        res1.get("message") == "发牌配置写入成功",
        "正常场景: 提示语应正确",
    )

    # 测试 2：缺少必填字段 Chair0
    payload2 = copy.deepcopy(get_valid_deal_payload())
    payload2.pop("Chair0", None)
    res2 = post_make_deal_start(api_url, payload2)
    assert_check(res2.get("success") is False, "异常场景: 缺少 Chair0 应返回 false")
    assert_check(
        "缺少必填字段" in str(res2.get("message", "")),
        "异常场景: 应提示缺少必填字段",
    )

    # 测试 3：牌号超出合法范围（将首张 1 改为 54）
    payload3 = copy.deepcopy(get_valid_deal_payload())
    payload3["Chair0"] = payload3["Chair0"].replace("1|", "54|", 1)
    res3 = post_make_deal_start(api_url, payload3)
    assert_check(res3.get("success") is False, "异常场景: 牌号越界应返回 false")

    # 测试 4：同一 Chair 内重复牌号
    payload4 = copy.deepcopy(get_valid_deal_payload())
    payload4["Chair0"] = "1|1|27|2|15|28|3|16|29|4|17|30|5|11|12|49|0"
    res4 = post_make_deal_start(api_url, payload4)
    assert_check(res4.get("success") is False, "异常场景: 字段内有重复牌号应返回 false")

    # 测试 5：Total 与各家手牌集合不一致（去掉 Total 最后一个牌号）
    payload5 = copy.deepcopy(get_valid_deal_payload())
    parts = payload5["Total"].split("|")
    payload5["Total"] = "|".join(parts[:-1])
    res5 = post_make_deal_start(api_url, payload5)
    assert_check(res5.get("success") is False, "异常场景: Total 集合不一致应返回 false")

    print("\n--- 测试执行完毕 ---")
    print(f"汇总: 通过 {_pass_count}，失败 {_fail_count}")
    return 1 if _fail_count else 0


def main() -> int:
    parser = argparse.ArgumentParser(description="发牌配置接口 /api/makedeal/start 测试")
    parser.add_argument(
        "--url",
        default=os.environ.get("MAKE_DEAL_API_URL", DEFAULT_API_URL),
        help=f"接口地址（默认: {DEFAULT_API_URL}）",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="仅打印示例 payload，不发起请求",
    )
    args = parser.parse_args()

    if args.dry_run:
        print(json.dumps(get_valid_deal_payload(), ensure_ascii=False, indent=2))
        return 0

    try:
        return run_tests(args.url)
    except httpx.HTTPError as exc:
        print(f"❌ HTTP 请求失败: {exc}", file=sys.stderr)
        return 1
    except Exception as exc:
        print(f"❌ 执行异常: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
