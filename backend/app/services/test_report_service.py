"""测试用例 + 场景汇总报表"""

from datetime import datetime, timezone
from typing import List

from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.models import AppIdModel, TestCaseModel
from app.schemas.test_scenarios import (
    TestReportCaseRow,
    TestReportScenarioRow,
    TestReportSchema,
    TestReportSummary,
)
def _escape_csv_cell(value: str) -> str:
    text = (value or "").replace('"', '""')
    if "," in text or '"' in text or "\n" in text:
        return f'"{text}"'
    return text


def _build_csv(rows: List[TestReportCaseRow]) -> str:
    header = (
        "用例ID,用例标题,用例状态,场景数,场景ID,场景标题,场景摘要,场景状态,场景时间,机器人步骤数,含后端数据"
    )
    lines = [header]
    for case in rows:
        if not case.scenarios:
            lines.append(
                ",".join([
                    _escape_csv_cell(case.case_id),
                    _escape_csv_cell(case.title),
                    _escape_csv_cell(case.status),
                    "0",
                    "", "", "", "", "", "", "",
                ])
            )
            continue
        for sc in case.scenarios:
            lines.append(
                ",".join([
                    _escape_csv_cell(case.case_id),
                    _escape_csv_cell(case.title),
                    _escape_csv_cell(case.status),
                    str(case.scenario_count),
                    _escape_csv_cell(sc.id),
                    _escape_csv_cell(sc.title),
                    _escape_csv_cell(sc.summary),
                    _escape_csv_cell(sc.status),
                    _escape_csv_cell(sc.created_at),
                    str(sc.robot_step_count),
                    "是" if sc.has_backend_payload else "否",
                ])
            )
    return "\n".join(lines) + "\n"


class TestReportService:
    def __init__(self, db: AsyncSession):
        self.db = db

    async def build_report(self, app: AppIdModel) -> TestReportSchema:
        from sqlalchemy import select

        result = await self.db.execute(
            select(TestCaseModel)
            .where(TestCaseModel.app_id == app.id)
            .options(selectinload(TestCaseModel.scenarios))
            .order_by(TestCaseModel.created_at.desc())
        )
        cases = list(result.scalars().all())

        status_counts: dict = {}
        report_rows: List[TestReportCaseRow] = []
        total_scenarios = 0
        cases_with_scenario = 0

        for case in cases:
            st = case.status or "pending"
            status_counts[st] = status_counts.get(st, 0) + 1
            scenarios = sorted(
                case.scenarios or [],
                key=lambda s: s.created_at or datetime.min.replace(tzinfo=timezone.utc),
                reverse=True,
            )
            sc_rows: List[TestReportScenarioRow] = []
            for sc in scenarios:
                sj = sc.scenario_json if isinstance(sc.scenario_json, dict) else {}
                robot = sj.get("robot_script") or []
                robot_count = len(robot) if isinstance(robot, list) else 0
                sc_rows.append(
                    TestReportScenarioRow(
                        id=sc.id,
                        title=sc.title or "",
                        summary=sc.summary or "",
                        status=sc.status or "ready",
                        created_at=sc.created_at.strftime("%Y-%m-%d %H:%M") if sc.created_at else "",
                        robot_step_count=robot_count,
                        has_backend_payload=bool(sj.get("backend_payload")),
                    )
                )
            if sc_rows:
                cases_with_scenario += 1
            total_scenarios += len(sc_rows)
            report_rows.append(
                TestReportCaseRow(
                    case_id=case.id,
                    title=case.title,
                    status=st,
                    prompt=case.prompt or "",
                    expected=case.expected or "",
                    tags=case.tags or [],
                    created_at=case.created_at.strftime("%Y-%m-%d %H:%M") if case.created_at else "",
                    scenario_count=len(sc_rows),
                    scenarios=sc_rows,
                )
            )

        now = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")
        summary = TestReportSummary(
            total_cases=len(cases),
            cases_with_scenario=cases_with_scenario,
            cases_without_scenario=len(cases) - cases_with_scenario,
            total_scenarios=total_scenarios,
            case_status=status_counts,
        )
        return TestReportSchema(
            app_id=app.id,
            app_name=app.name or app.app_id,
            generated_at=now,
            summary=summary,
            rows=report_rows,
            csv_content=_build_csv(report_rows),
        )
