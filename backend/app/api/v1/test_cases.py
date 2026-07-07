import json
from typing import List

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import PlainTextResponse, Response
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.schemas.test_cases import TestCaseSchema
from app.schemas.test_scenarios import (
    BatchResetResponse,
    TestCaseDetailSchema,
    TestReportSchema,
    TestScenarioCreate,
    TestScenarioSchema,
)
from app.services.app_id_service import AppIdService
from app.services.test_case_service import TestCaseService
from app.services.test_report_service import TestReportService
from app.services.test_scenario_service import TestScenarioService, extract_scenario_meta
from app.business.scenario_normalize import (
    normalize_scenario_json,
    play_sequence_actors,
)
from app.utils.scenario_validate import assert_scenario_output
from app.core.prompts import parse_scenario_build_output
from app.schemas.deck_config import deck_config_from_app

router = APIRouter(prefix="/test-cases", tags=["test-cases"])


def _to_schema(obj, scenario_count: int = 0) -> TestCaseSchema:
    return TestCaseSchema(
        id=obj.id,
        app_id=obj.app_id,
        title=obj.title,
        prompt=obj.prompt or "",
        expected=obj.expected or "",
        status=obj.status or "pending",
        priority=obj.priority or 0,
        tags=obj.tags or [],
        created_at=obj.created_at.strftime("%Y-%m-%d %H:%M") if obj.created_at else "",
        scenario_count=scenario_count,
    )


@router.get("", response_model=List[TestCaseSchema])
async def list_test_cases(
    app_id: str = Query(..., description="应用内部 ID（app_ids.id）"),
    db: AsyncSession = Depends(get_db),
) -> List[TestCaseSchema]:
    """按应用列出已保存的测试用例。"""
    app = await AppIdService(db).get_by_id(app_id)
    if not app:
        raise HTTPException(status_code=404, detail="应用不存在")

    items = await TestCaseService(db).list_by_app(app_id)
    scenario_counts = await TestScenarioService(db).count_by_test_cases_for_app(app_id)
    return [_to_schema(x, scenario_counts.get(x.id, 0)) for x in items]


async def _require_app(db: AsyncSession, app_id: str):
    app = await AppIdService(db).get_by_id(app_id)
    if not app:
        raise HTTPException(status_code=404, detail="应用不存在")
    return app


@router.get("/report", response_model=TestReportSchema)
async def export_test_report(
    app_id: str = Query(..., description="应用内部 ID"),
    db: AsyncSession = Depends(get_db),
) -> TestReportSchema:
    """汇总当前应用下全部测试用例与对局场景，生成报表数据。"""
    app = await _require_app(db, app_id)
    return await TestReportService(db).build_report(app)


@router.get("/report/download")
async def download_test_report_csv(
    app_id: str = Query(..., description="应用内部 ID"),
    db: AsyncSession = Depends(get_db),
):
    """下载 CSV 格式测试报表。"""
    app = await _require_app(db, app_id)
    report = await TestReportService(db).build_report(app)
    filename = f"test_report_{app.app_id}_{report.generated_at.replace(' ', '_').replace(':', '-')}.csv"
    return PlainTextResponse(
        content=report.csv_content,
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@router.get("/report/download-json")
async def download_test_report_json(
    app_id: str = Query(..., description="应用内部 ID"),
    db: AsyncSession = Depends(get_db),
):
    """下载 JSON 格式测试报表。"""
    app = await _require_app(db, app_id)
    report = await TestReportService(db).build_report(app)
    filename = f"test_report_{app.app_id}.json"
    body = json.dumps(report.model_dump(), ensure_ascii=False, indent=2)
    return Response(
        content=body.encode("utf-8"),
        media_type="application/json; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@router.post("/batch-reset", response_model=BatchResetResponse)
async def batch_reset_scenarios_for_rerun(
    app_id: str = Query(..., description="应用内部 ID"),
    clear_scenarios: bool = Query(True, description="是否清空全部用例场景"),
    reset_case_status: bool = Query(True, description="是否将用例状态重置为待执行"),
    db: AsyncSession = Depends(get_db),
) -> BatchResetResponse:
    """
    清空已生成的对局场景并重置用例状态，便于整批重跑。
    不删除测试用例本身。
    """
    await _require_app(db, app_id)
    deleted = 0
    reset_count = 0
    if clear_scenarios:
        deleted = await TestScenarioService(db).delete_all_by_app(app_id)
    if reset_case_status:
        reset_count = await TestCaseService(db).reset_status_by_app(app_id, "pending")
    return BatchResetResponse(
        deleted_scenarios=deleted,
        reset_cases=reset_count,
        message="已清空场景并重置用例状态，可重新生成场景后执行测试",
    )


def _scenario_to_schema(obj) -> TestScenarioSchema:
    return TestScenarioSchema(
        id=obj.id,
        test_case_id=obj.test_case_id,
        app_id=obj.app_id or "",
        title=obj.title or "测试场景",
        summary=obj.summary or "",
        scenario_json=obj.scenario_json if isinstance(obj.scenario_json, dict) else {},
        status=obj.status or "ready",
        created_at=obj.created_at.strftime("%Y-%m-%d %H:%M") if obj.created_at else "",
        execution_steps=[],
    )


@router.get("/{case_id}", response_model=TestCaseDetailSchema)
async def get_test_case_detail(case_id: str, db: AsyncSession = Depends(get_db)) -> TestCaseDetailSchema:
    """测试用例详情 + 用例场景列表。"""
    case = await TestScenarioService(db).get_test_case_with_scenarios(case_id)
    if not case:
        raise HTTPException(status_code=404, detail="测试用例不存在")
    scenarios = sorted(case.scenarios or [], key=lambda s: s.created_at or "", reverse=True)
    base = _to_schema(case)
    return TestCaseDetailSchema(
        **base.model_dump(),
        scenarios=[_scenario_to_schema(s) for s in scenarios],
    )


@router.post("/{case_id}/scenarios", response_model=TestScenarioSchema)
async def create_test_scenario(
    case_id: str,
    payload: TestScenarioCreate,
    db: AsyncSession = Depends(get_db),
) -> TestScenarioSchema:
    """保存 AI 生成的测试场景。"""
    if payload.test_case_id != case_id:
        raise HTTPException(status_code=400, detail="test_case_id 与路径不一致")

    case = await TestCaseService(db).get_by_id(case_id)
    if not case:
        raise HTTPException(status_code=404, detail="测试用例不存在")
    if case.app_id != payload.app_id:
        raise HTTPException(status_code=400, detail="应用与测试用例不匹配")

    test_case_ctx = {
        "title": case.title,
        "prompt": case.prompt,
        "expected": case.expected,
    }
    app = await AppIdService(db).get_by_id(payload.app_id)
    role_count = int(app.role_count or 3) if app else 3
    deck_config = deck_config_from_app(app).model_dump() if app else None
    raw_text = (payload.scenario_raw or "").strip()
    if raw_text:
        try:
            scenario_json = parse_scenario_build_output(
                raw_text,
                test_case=test_case_ctx,
                role_count=role_count,
                deck_config=deck_config,
            )
        except (ValueError, json.JSONDecodeError) as exc:
            raise HTTPException(status_code=400, detail=f"场景 JSON 解析失败: {exc}") from exc
    else:
        scenario_json = normalize_scenario_json(
            payload.scenario_json or {},
            test_case=test_case_ctx,
        )

    try:
        assert_scenario_output(
            scenario_json,
            role_count=role_count,
            deck_config=deck_config,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    play_seq = scenario_json.get("play_sequence") or []
    actors = play_sequence_actors(play_seq if isinstance(play_seq, list) else [])
    if isinstance(play_seq, list) and play_seq and len(actors) < 2:
        raise HTTPException(
            status_code=400,
            detail=(
                "play_sequence 须包含多个角色（0/1/2）的完整步骤，不可仅主角；"
                "配角 Throw/Pass/NoAfford 必须写在 play_sequence 中"
            ),
        )
    title, summary = extract_scenario_meta(scenario_json)
    if payload.title.strip():
        title = payload.title.strip()[:256]
    if payload.summary.strip():
        summary = payload.summary.strip()

    obj = await TestScenarioService(db).create({
        "test_case_id": case_id,
        "app_id": payload.app_id,
        "title": title,
        "summary": summary,
        "scenario_json": scenario_json,
        "status": "ready",
    })
    if (case.status or "pending") == "pending":
        await TestCaseService(db).update(case_id, {"status": "ready"})
    return _scenario_to_schema(obj)


@router.delete("/{case_id}/scenarios/{scenario_id}")
async def delete_test_scenario(
    case_id: str,
    scenario_id: str,
    db: AsyncSession = Depends(get_db),
) -> dict:
    """删除单条用例场景。"""
    case = await TestCaseService(db).get_by_id(case_id)
    if not case:
        raise HTTPException(status_code=404, detail="测试用例不存在")

    scenario_svc = TestScenarioService(db)
    scenario = await scenario_svc.get_by_id(scenario_id)
    if not scenario or scenario.test_case_id != case_id:
        raise HTTPException(status_code=404, detail="场景不存在")

    ok = await scenario_svc.delete(scenario_id)
    if not ok:
        raise HTTPException(status_code=404, detail="场景不存在")

    remaining = await scenario_svc.list_by_test_case(case_id)
    if not remaining and (case.status or "") == "ready":
        await TestCaseService(db).update(case_id, {"status": "pending"})

    return {"message": "已删除场景", "id": scenario_id, "case_id": case_id}


@router.delete("/{case_id}")
async def delete_test_case(case_id: str, db: AsyncSession = Depends(get_db)) -> dict:
    ok = await TestCaseService(db).delete(case_id)
    if not ok:
        raise HTTPException(status_code=404, detail="测试用例不存在")
    return {"message": "已删除", "id": case_id}
