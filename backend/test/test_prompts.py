# -*- coding: utf-8 -*-
"""
LLM 提示词输出验证（真实调用模型）。

验证四类业务输出：
  1. 测试用例生成 P1/P2/P3 → CSV
  2. 测试场景生成 P4 → 直接生成 / Planner / Builder / 全部边界场景（单张用例）
  3. 对局前置初始化 P4b → JSON（主角/配角两套操作模版）
  4. 完整牌局剧本 P5 → JSON（多牌组、全角色可控）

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
import time
import unittest
from concurrent.futures import ThreadPoolExecutor, as_completed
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
    build_match_setup_messages,
    build_play_script_messages,
    build_scenario_build_messages,
    build_scenario_planner_messages,
    parse_scenario_planner_output,
    build_special_prompt,
)
from llm_output_helpers import (  # noqa: E402
    OUTPUT_ROOT,
    create_llm_service,
    invoke_prompt,
    save_llm_output,
    validate_match_setup_json,
    validate_play_script_json,
    validate_scenario_json,
    validate_scenario_planner_json,
    validate_test_case_csv,
)
from prompt_fixtures import (  # noqa: E402
    ALL_LLM_CASES,
    LLM_MATCH_SETUP_CASES,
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


def _run_match_setup_gen(case: dict) -> dict:
    """调用 LLMService.generate_match_setup() 验证 P4b 接口。"""
    system, user = build_match_setup_messages(
        case["rules"],
        case["match_setup_config"],
        case.get("user_hint", ""),
    )
    svc = create_llm_service()
    print(f"[LLM] 开始调用 {case['id']} | model={settings.llm_model} | interface=generate_match_setup")
    start = time.perf_counter()
    try:
        output = svc.generate_match_setup(
            case["rules"],
            case["match_setup_config"],
            case.get("user_hint", ""),
        )
    except Exception as exc:
        elapsed = time.perf_counter() - start
        return {
            "ok": False,
            "issues": [str(exc)],
            "case_id": case["id"],
            "case_name": case["name"],
            "output_type": "MATCH_SETUP_JSON",
            "llm_elapsed_sec": round(elapsed, 2),
            "text": "",
        }
    elapsed = time.perf_counter() - start
    print(f"[LLM] {case['id']} 完成，耗时 {elapsed:.1f}s，输出 {len(output)} 字符")

    report = validate_match_setup_json(output)
    report["llm_elapsed_sec"] = round(elapsed, 2)
    report["case_id"] = case["id"]
    report["case_name"] = case["name"]
    report["output_type"] = "MATCH_SETUP_JSON"
    report["prompt_chars"] = {"system": len(system), "user": len(user)}
    _attach_prompt_meta(report, case, system, user)
    save_llm_output("match_setups", case["id"], output, report)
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


def _run_scenario_planner(case: dict) -> dict:
    system, user = build_scenario_planner_messages(
        case["rules"],
        case["test_case"],
        case["card_type_examples"],
        case["user_hint"],
    )
    output, elapsed = invoke_prompt(system, user, label=case["id"])
    report = validate_scenario_planner_json(output)
    report["llm_elapsed_sec"] = round(elapsed, 2)
    report["case_id"] = case["id"]
    report["case_name"] = case["name"]
    report["output_type"] = "SCENARIO_PLANNER_JSON"
    if report.get("data"):
        report["tag_count"] = len(report["data"].get("boundary_tags") or [])
    _attach_prompt_meta(report, case, system, user)
    save_llm_output("scenarios", case["id"], output, report)
    return report


def _run_scenario_build(case: dict) -> dict:
    tag = case["boundary_tag"]
    system, user = build_scenario_build_messages(
        case["rules"],
        case["test_case"],
        tag,
        case["card_type_examples"],
        case["user_hint"],
    )
    output, elapsed = invoke_prompt(system, user, label=case["id"])
    report = validate_scenario_json(output)
    report["llm_elapsed_sec"] = round(elapsed, 2)
    report["case_id"] = case["id"]
    report["case_name"] = case["name"]
    report["variant"] = tag.get("tag_id", "")
    report["variant_label"] = tag.get("label", "")
    report["output_type"] = "JSON"
    if report.get("data"):
        report["scenario_title"] = report["data"].get("scenario_title", "")
    _attach_prompt_meta(report, case, system, user)
    save_llm_output("scenarios", case["id"], output, report)
    return report


def _run_scenario_all(case: dict) -> dict:
    """Planner 拆解全部边界标签，再并行为每条标签生成场景。"""
    planner_report = _run_scenario_planner(
        {**case, "id": f"{case['id']}_planner", "name": f"{case['name']}-Planner"}
    )
    tags = []
    if planner_report.get("data"):
        tags = planner_report["data"].get("boundary_tags") or []
    if not tags:
        planner_report["ok"] = False
        planner_report.setdefault("issues", []).append("Planner 未产出 boundary_tags")
        return planner_report

    def _build_one(tag: dict) -> dict:
        tag_id = str(tag.get("tag_id") or tag.get("label") or "tag")
        sub = {
            **case,
            "id": f"{case['id']}/{tag_id}",
            "name": f"{case['name']}-{tag.get('label', tag_id)}",
            "stage": "build",
            "boundary_tag": tag,
        }
        return _run_scenario_build(sub)

    build_reports: list[dict] = []
    workers = min(len(tags), 8)
    with ThreadPoolExecutor(max_workers=workers) as executor:
        futures = [executor.submit(_build_one, tag) for tag in tags]
        for fut in as_completed(futures):
            build_reports.append(fut.result())

    ok_count = sum(1 for r in build_reports if r.get("ok"))
    issues: list[str] = []
    for r in build_reports:
        if not r.get("ok"):
            issues.append(f"{r.get('variant', '?')}: {r.get('issues', [])}")

    elapsed = (planner_report.get("llm_elapsed_sec") or 0) + sum(
        r.get("llm_elapsed_sec") or 0 for r in build_reports
    )
    summary: dict = {
        "ok": bool(planner_report.get("ok")) and ok_count == len(tags),
        "issues": issues,
        "case_id": case["id"],
        "case_name": case["name"],
        "output_type": "SCENARIO_ALL_JSON",
        "tag_count": len(tags),
        "build_ok_count": ok_count,
        "build_total": len(tags),
        "planner_tag_count": len(tags),
        "llm_elapsed_sec": round(elapsed, 2),
        "scenarios": [
            {
                "tag_id": r.get("variant"),
                "label": r.get("variant_label"),
                "ok": r.get("ok"),
                "scenario_title": r.get("scenario_title", ""),
                "play_steps": r.get("play_steps", 0),
            }
            for r in sorted(build_reports, key=lambda x: str(x.get("variant", "")))
        ],
        "text": json.dumps(
            {"boundary_tags": tags, "scenarios": [r.get("data") for r in build_reports if r.get("data")]},
            ensure_ascii=False,
            indent=2,
        ),
    }
    _attach_prompt_meta(summary, case, "", "planner + parallel build all tags")
    save_llm_output("scenarios", case["id"], summary["text"], summary)
    return summary


def _run_scenario_pipeline(case: dict) -> dict:
    planner_report = _run_scenario_planner(
        {**case, "id": f"{case['id']}_planner", "name": f"{case['name']}-Planner"}
    )
    tags = []
    if planner_report.get("data"):
        tags = planner_report["data"].get("boundary_tags") or []
    if not tags:
        planner_report["ok"] = False
        planner_report.setdefault("issues", []).append("Planner 未产出 boundary_tags")
        return planner_report
    first_tag = tags[0]
    build_case = {
        **case,
        "id": case["id"],
        "name": f"{case['name']}-Builder",
        "stage": "build",
        "boundary_tag": first_tag,
    }
    build_report = _run_scenario_build(build_case)
    build_report["planner_tag_count"] = len(tags)
    build_report["pipeline"] = True
    return build_report


def _run_scenario_gen(case: dict) -> dict:
    stage = case.get("stage", "build")
    if stage == "planner":
        return _run_scenario_planner(case)
    if stage == "pipeline":
        return _run_scenario_pipeline(case)
    if stage == "all":
        return _run_scenario_all(case)
    return _run_scenario_build(case)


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
    elif report.get("output_type") == "SCENARIO_PLANNER_JSON":
        print(f"    边界标签数: {report.get('tag_count', 0)}")
    elif report.get("output_type") == "SCENARIO_ALL_JSON":
        print(f"    边界标签数: {report.get('tag_count', 0)}")
        print(f"    场景成功  : {report.get('build_ok_count', 0)} / {report.get('build_total', 0)}")
        for row in report.get("scenarios") or []:
            mark = "✓" if row.get("ok") else "✗"
            print(f"      {mark} {row.get('tag_id')}: {row.get('scenario_title') or row.get('label')}")
    elif report.get("output_type") == "JSON":
        print(f"    场景标题 : {report.get('scenario_title', '')}")
        print(f"    出牌步数 : {report.get('play_steps', 0)}")
        print(f"    Card枚举 : {report.get('card_count', 0)} 个")
        print(f"    Btn枚举  : {report.get('btn_count', 0)} 个")
        if report.get("pipeline"):
            print(f"    Pipeline : planner 产出 {report.get('planner_tag_count', 0)} 条标签后构建首条")
    elif report.get("output_type") == "MATCH_SETUP_JSON":
        print(f"    初始化标题: {report.get('setup_title', '')}")
        print(f"    主角动作步 : {report.get('protagonist_action_steps', 0)}")
        print(f"    配角动作步 : {report.get('supporting_action_steps', 0)}")
        print(f"    Btn枚举    : {report.get('btn_count', 0)} 个")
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
    elif report["case_id"].startswith("match_setup"):
        category = "match_setups"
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
    for c in LLM_TEST_CASE_GEN_CASES + LLM_SCENARIO_GEN_CASES + LLM_MATCH_SETUP_CASES + LLM_PLAY_SCRIPT_CASES:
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
class TestLLMMatchSetupGeneration(unittest.TestCase):
    """P4b：对局前置初始化 JSON（主角/配角模版）。"""

    def test_match_setup_ddz(self):
        report = _run_match_setup_gen(ALL_LLM_CASES["match_setup_ddz"])
        if not report["ok"]:
            self.fail(f"[{report['case_id']}] {report['issues']}")
        self.assertGreaterEqual(report.get("protagonist_action_steps", 0), 1)
        self.assertGreaterEqual(report.get("supporting_action_steps", 0), 1)
        _print_case_result(report, show_full=True)


@unittest.skipUnless(_HAS_API_KEY, _SKIP_REASON)
class TestLLMScenarioGeneration(unittest.TestCase):
    """P4：单张出牌用例 — 场景生成（结果落盘 test/output/llm/scenarios/）。"""

    def test_scenario_direct_single(self):
        """用例直接生成场景：Planner 串联 + Builder 首条边界场景。"""
        self._run_one("scenario_direct_single")

    def test_scenario_planner_single(self):
        """用例生成边界标签列表（Planner JSON）。"""
        self._run_one("scenario_planner_single")

    def test_scenario_build_single(self):
        """指定边界标签搭建对战场景（Builder JSON）。"""
        self._run_one("scenario_build_single")

    def test_scenario_all_single(self):
        """用例生成全部边界场景：Planner + 各标签并行 Builder。"""
        self._run_one("scenario_all_single")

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
        selected = LLM_TEST_CASE_GEN_CASES + LLM_SCENARIO_GEN_CASES + LLM_MATCH_SETUP_CASES + LLM_PLAY_SCRIPT_CASES

    total = len(selected)
    print(PROMPT_INDEX_CATALOG)
    print(f"\n开始执行 {total} 个 case，模型: {settings.llm_model}\n")

    failed = 0
    for seq, case in enumerate(selected, start=1):
        _print_case_header(case, seq, total)
        try:
            if case["id"].startswith("gen_play_script"):
                report = _run_play_script_gen(case)
            elif case["id"].startswith("match_setup"):
                report = _run_match_setup_gen(case)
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
    suite.addTests(loader.loadTestsFromTestCase(TestLLMMatchSetupGeneration))
    suite.addTests(loader.loadTestsFromTestCase(TestLLMScenarioGeneration))
    runner = unittest.TextTestRunner(verbosity=2 if args.verbose else 1)
    result = runner.run(suite)
    return 0 if result.wasSuccessful() else 1


if __name__ == "__main__":
    raise SystemExit(main())
