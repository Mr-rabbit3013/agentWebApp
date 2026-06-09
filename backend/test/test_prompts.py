# -*- coding: utf-8 -*-
"""
LLM 提示词输出验证（真实调用模型）。

验证三类业务输出：
  1. 测试用例生成 P1/P2/P3 → CSV
  2. 测试场景生成 P4 → JSON（单用例单场景）
  3. 完整牌局剧本 P5 → JSON（多牌组、全角色可控）

在 backend 目录下运行（需配置 .env 中 DASHSCOPE_API_KEY）：
  python3 test/test_prompts.py                 # 跑全部，控制台输出完整模型结果
  python3 test/test_prompts.py -c gen_active   # 只跑单个 case
  python3 test/test_prompts.py --list          # 列出 case 与提示词索引映射
  python3 test/test_prompts.py --catalog       # 打印提示词索引目录
  python3 test/test_prompts.py --quiet         # 仅摘要，不打印完整模型输出

文件落盘：test/output/llm/test_cases/ 与 test/output/llm/scenarios/
"""
from __future__ import annotations

import argparse
import json
import sys
import unittest
from pathlib import Path

_TEST_DIR = Path(__file__).resolve().parent
_BACKEND_ROOT = _TEST_DIR.parent
for _p in (_BACKEND_ROOT, _TEST_DIR):
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))

from dotenv import load_dotenv  # noqa: E402

load_dotenv(_BACKEND_ROOT / ".env")

from app.core.config import settings  # noqa: E402
from app.core.prompts import (  # noqa: E402
    ACTIVE_USER_TEMPLATE,
    FOLLOW_USER_TEMPLATE,
    SPECIAL_USER_TEMPLATE,
    build_active_prompt,
    build_follow_prompt,
    build_play_script_messages,
    build_scenario_variant_prompt,
    build_special_prompt,
)
from llm_output_helpers import (  # noqa: E402
    OUTPUT_ROOT,
    invoke_prompt,
    save_llm_output,
    validate_play_script_json,
    validate_scenario_json,
    validate_test_case_csv,
)
from prompt_fixtures import (  # noqa: E402
    ALL_LLM_CASES,
    LLM_PLAY_SCRIPT_CASES,
    LLM_SCENARIO_GEN_CASES,
    LLM_TEST_CASE_GEN_CASES,
    PROMPT_INDEX_CATALOG,
)

_HAS_API_KEY = bool(settings.dashscope_api_key and settings.dashscope_api_key != "sk-your-dashscope-api-key")
_SKIP_REASON = "缺少有效 DASHSCOPE_API_KEY，请在 backend/.env 中配置"

_SEP = "=" * 80
_SUB_SEP = "-" * 80


def _build_test_case_prompts(kind: str, rules: str, user_hint: str) -> tuple[str, str]:
    builders = {
        "active": (build_active_prompt, ACTIVE_USER_TEMPLATE),
        "follow": (build_follow_prompt, FOLLOW_USER_TEMPLATE),
        "special": (build_special_prompt, SPECIAL_USER_TEMPLATE),
    }
    build_fn, user_tpl = builders[kind]
    return build_fn(rules, user_hint), user_tpl


def _attach_prompt_meta(report: dict, case: dict, system: str, user: str) -> dict:
    report["prompt_index"] = case.get("prompt_index", "")
    report["prompt_index_label"] = case.get("prompt_index_label", "")
    report["prompt_system"] = case.get("prompt_system", "")
    report["prompt_user"] = case.get("prompt_user", "")
    report["prompt_location"] = case.get("prompt_location", "")
    report["system_chars"] = len(system)
    report["user_chars"] = len(user)
    return report


# P5 输出较长，限制 max_tokens 避免生成过久
_PLAY_SCRIPT_MAX_TOKENS = 24000


def _run_test_case_gen(case: dict) -> dict:
    system, user = _build_test_case_prompts(case["kind"], case["rules"], case["user_hint"])
    output, elapsed = invoke_prompt(system, user, label=case["id"])
    report = validate_test_case_csv(output, case["direction"])
    report["llm_elapsed_sec"] = round(elapsed, 2)
    report["case_id"] = case["id"]
    report["case_name"] = case["name"]
    report["output_type"] = "CSV"
    _attach_prompt_meta(report, case, system, user)
    save_llm_output("test_cases", case["id"], output, report)
    return report


def _run_play_script_gen(case: dict) -> dict:
    system, user = build_play_script_messages(
        case["rules"],
        case["script_brief"],
        case["card_type_examples"],
        case["user_hint"],
    )
    output, elapsed = invoke_prompt(
        system,
        user,
        label=case["id"],
        max_tokens=_PLAY_SCRIPT_MAX_TOKENS,
    )
    report = validate_play_script_json(output)
    report["llm_elapsed_sec"] = round(elapsed, 2)
    report["prompt_chars"] = {"system": len(system), "user": len(user)}
    report["case_id"] = case["id"]
    report["case_name"] = case["name"]
    report["output_type"] = "PLAY_SCRIPT_JSON"
    if report.get("data"):
        report["script_title"] = report["data"].get("script_title", "")
    _attach_prompt_meta(report, case, system, user)
    save_llm_output("play_scripts", case["id"], output, report)
    return report


def _run_scenario_gen(case: dict) -> dict:
    system, user = build_scenario_variant_prompt(
        case["variant"],
        case["rules"],
        case["test_case"],
        case["card_type_examples"],
        case["user_hint"],
    )
    output, elapsed = invoke_prompt(system, user, label=case["id"])
    report = validate_scenario_json(output)
    report["llm_elapsed_sec"] = round(elapsed, 2)
    report["case_id"] = case["id"]
    report["case_name"] = case["name"]
    report["variant"] = case["variant"]
    report["variant_label"] = case.get("variant_label", "")
    report["output_type"] = "JSON"
    if report.get("data"):
        report["scenario_title"] = report["data"].get("scenario_title", "")
    _attach_prompt_meta(report, case, system, user)
    save_llm_output("scenarios", case["id"], output, report)
    return report


def _print_case_header(case: dict, seq: int, total: int) -> None:
    print(_SEP)
    print(f"[{seq}/{total}] 测试入口: {case['id']}")
    print(f"  名称       : {case['name']}")
    print(f"  提示词索引 : {case.get('prompt_index', '?')} — {case.get('prompt_index_label', '')}")
    print(f"  System     : {case.get('prompt_system', '')}")
    print(f"  User       : {case.get('prompt_user', '')}")
    print(f"  源码位置   : {case.get('prompt_location', '')}")
    if case.get("variant"):
        print(f"  场景变体   : {case.get('variant')} ({case.get('variant_label', '')})")
    print(_SEP)


def _print_case_result(report: dict, *, show_full: bool = True) -> None:
    ok = report.get("ok", False)
    print(f"\n>>> 校验结果: {'✓ PASS' if ok else '✗ FAIL'}")
    if report.get("llm_elapsed_sec") is not None:
        print(f"    LLM 耗时  : {report['llm_elapsed_sec']}s")
    if report.get("prompt_chars"):
        pc = report["prompt_chars"]
        print(f"    提示词长度: system={pc.get('system', 0)} user={pc.get('user', 0)} 字")
    print(f"    输出类型 : {report.get('output_type', '')}")
    print(f"    提示词   : {report.get('prompt_index')} {report.get('prompt_index_label', '')}")

    if report.get("output_type") == "CSV":
        print(f"    数据行数 : {report.get('row_count', 0)}")
        print(f"    type命中 : {report.get('type_hits', [])}")
    elif report.get("output_type") == "JSON":
        print(f"    场景标题 : {report.get('scenario_title', '')}")
        print(f"    出牌步数 : {report.get('play_steps', 0)}")
        print(f"    Card枚举 : {report.get('card_count', 0)} 个")
        print(f"    Btn枚举  : {report.get('btn_count', 0)} 个")
    elif report.get("output_type") == "PLAY_SCRIPT_JSON":
        print(f"    剧本标题 : {report.get('script_title', '')}")
        print(f"    牌组数量 : {report.get('group_count', 0)} ({report.get('group_ids', [])})")
        print(f"    总出牌步 : {report.get('total_play_steps', 0)}")
        print(f"    机器人指令: {report.get('robot_cmd_count', 0)} 条")
        print(f"    覆盖矩阵 : {report.get('coverage_count', 0)} 条")
        print(f"    Card枚举 : {report.get('card_count', 0)} 个")
        print(f"    Btn枚举  : {report.get('btn_count', 0)} 个")

    issues = report.get("issues") or []
    if issues:
        print(f"    问题列表 : {issues}")

    saved = OUTPUT_ROOT
    if report["case_id"].startswith("gen_play_script"):
        category = "play_scripts"
    elif report["case_id"].startswith("gen_"):
        category = "test_cases"
    else:
        category = "scenarios"
    print(f"    落盘路径 : {saved / category / report['case_id'] / 'latest_output.txt'}")

    text = report.get("text") or ""
    if not text:
        print("\n>>> 模型输出: （空）")
        return

    print(f"\n>>> 模型输出（共 {len(text)} 字符）")
    print(_SUB_SEP)
    if show_full:
        print(text)
    else:
        preview = text[:1200]
        print(preview)
        if len(text) > 1200:
            print(f"\n... 已截断，完整内容见落盘文件（--quiet 模式）")
    print(_SUB_SEP)


def _print_case_list() -> None:
    print(PROMPT_INDEX_CATALOG)
    print("\n测试入口 ↔ 提示词索引 对照表")
    print(_SUB_SEP)
    print(f"{'case_id':<30} {'索引':<4} {'说明'}")
    print(_SUB_SEP)
    for c in LLM_TEST_CASE_GEN_CASES + LLM_SCENARIO_GEN_CASES + LLM_PLAY_SCRIPT_CASES:
        print(f"{c['id']:<30} {c.get('prompt_index', '?'):<4} {c.get('prompt_index_label', c['name'])}")
    print(_SUB_SEP)
    print(f"\n运行示例: python3 test/test_prompts.py -c gen_active")
    print(f"输出目录  : {OUTPUT_ROOT}")


@unittest.skipUnless(_HAS_API_KEY, _SKIP_REASON)
class TestLLMTestCaseGeneration(unittest.TestCase):
    """P1/P2/P3：测试用例生成 CSV 输出。"""

    def test_gen_active(self):
        report = _run_test_case_gen(ALL_LLM_CASES["gen_active"])
        self._assert_csv(report)

    def test_gen_follow(self):
        report = _run_test_case_gen(ALL_LLM_CASES["gen_follow"])
        self._assert_csv(report)

    def test_gen_special(self):
        report = _run_test_case_gen(ALL_LLM_CASES["gen_special"])
        self._assert_csv(report)

    def _assert_csv(self, report: dict) -> None:
        if not report["ok"]:
            self.fail(f"[{report['case_id']}] {report['issues']}")
        self.assertGreaterEqual(report["row_count"], 3)
        _print_case_result(report, show_full=True)


@unittest.skipUnless(_HAS_API_KEY, _SKIP_REASON)
class TestLLMPlayScriptGeneration(unittest.TestCase):
    """P5：完整牌局剧本 JSON 输出。"""

    def test_gen_play_script(self):
        report = _run_play_script_gen(ALL_LLM_CASES["gen_play_script"])
        self._assert_play_script(report)

    def test_gen_play_script_antagonist(self):
        report = _run_play_script_gen(ALL_LLM_CASES["gen_play_script_antagonist"])
        self._assert_play_script(report)

    def _assert_play_script(self, report: dict) -> None:
        if not report["ok"]:
            self.fail(f"[{report['case_id']}] {report['issues']}")
        self.assertGreaterEqual(report["group_count"], 2)
        _print_case_result(report, show_full=True)


@unittest.skipUnless(_HAS_API_KEY, _SKIP_REASON)
class TestLLMScenarioGeneration(unittest.TestCase):
    """P4：测试场景生成 JSON 输出。"""

    def test_scenario_robot_active(self):
        self._run_one("scenario_robot_active")

    def test_scenario_landlord_leads(self):
        self._run_one("scenario_landlord_leads")

    def test_scenario_farmer_up_leads(self):
        self._run_one("scenario_farmer_up_leads")

    def test_scenario_no_afford_chain(self):
        self._run_one("scenario_no_afford_chain")

    def test_scenario_edge_cards(self):
        self._run_one("scenario_edge_cards")

    def test_scenario_farmer_down_leads(self):
        self._run_one("scenario_farmer_down_leads")

    def _run_one(self, case_id: str) -> None:
        report = _run_scenario_gen(ALL_LLM_CASES[case_id])
        if not report["ok"]:
            self.fail(f"[{case_id}] {report['issues']}")
        _print_case_result(report, show_full=True)


def _run_cases_interactive(
    case_ids: list[str] | None,
    *,
    show_full: bool = True,
) -> int:
    if not _HAS_API_KEY:
        print(_SKIP_REASON)
        return 1

    selected: list[dict] = []
    if case_ids:
        for cid in case_ids:
            if cid not in ALL_LLM_CASES:
                print(f"未知 case: {cid}")
                _print_case_list()
                return 1
            selected.append(ALL_LLM_CASES[cid])
    else:
        selected = LLM_TEST_CASE_GEN_CASES + LLM_SCENARIO_GEN_CASES + LLM_PLAY_SCRIPT_CASES

    total = len(selected)
    print(PROMPT_INDEX_CATALOG)
    print(f"\n开始执行 {total} 个 case，模型: {settings.llm_model}\n")

    failed = 0
    for seq, case in enumerate(selected, start=1):
        _print_case_header(case, seq, total)
        try:
            if case["id"].startswith("gen_play_script"):
                report = _run_play_script_gen(case)
            elif case["id"].startswith("gen_"):
                report = _run_test_case_gen(case)
            else:
                report = _run_scenario_gen(case)
            _print_case_result(report, show_full=show_full)
            if not report["ok"]:
                failed += 1
        except Exception as exc:
            print(f"\n>>> 执行异常: {exc}")
            failed += 1

    print(_SEP)
    print(f"汇总: {total - failed}/{total} 通过，{failed} 失败")
    print(f"落盘: {OUTPUT_ROOT}")
    print(_SEP)
    return 1 if failed else 0


def main() -> int:
    parser = argparse.ArgumentParser(
        description="LLM 提示词输出验证：控制台打印模型结果 + 提示词索引对照"
    )
    parser.add_argument("-c", "--case", action="append", dest="cases", metavar="CASE_ID")
    parser.add_argument("--list", action="store_true", help="列出测试入口与提示词索引对照")
    parser.add_argument("--catalog", action="store_true", help="仅打印提示词索引目录")
    parser.add_argument("--quiet", action="store_true", help="控制台只显示摘要，不打印完整模型输出")
    parser.add_argument("--unittest", action="store_true", help="使用 unittest 运行")
    parser.add_argument("-v", "--verbose", action="store_true", help="unittest 详细模式")
    args = parser.parse_args()

    if args.catalog:
        print(PROMPT_INDEX_CATALOG)
        return 0

    if args.list:
        _print_case_list()
        return 0

    show_full = not args.quiet

    if args.cases or not args.unittest:
        return _run_cases_interactive(args.cases, show_full=show_full)

    loader = unittest.defaultTestLoader()
    suite = unittest.TestSuite()
    suite.addTests(loader.loadTestsFromTestCase(TestLLMTestCaseGeneration))
    suite.addTests(loader.loadTestsFromTestCase(TestLLMPlayScriptGeneration))
    suite.addTests(loader.loadTestsFromTestCase(TestLLMScenarioGeneration))
    runner = unittest.TextTestRunner(verbosity=2 if args.verbose else 1)
    result = runner.run(suite)
    return 0 if result.wasSuccessful() else 1


if __name__ == "__main__":
    raise SystemExit(main())
