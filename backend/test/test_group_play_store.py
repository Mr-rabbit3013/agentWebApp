"""TestGroupPlayStore runtime/archive 分表测试。"""

from __future__ import annotations

import asyncio

import pytest
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.models import Base, TestGroupModel
from app.services.test_group_play_store import TestGroupPlayStore, merge_timeline_with_sequence


def test_merge_timeline_with_sequence_marks_in_progress():
    full_seq = [
        {"step": 1, "actor": "0", "action": "play", "cards": []},
        {"step": 2, "actor": "1", "action": "play", "cards": []},
    ]
    persisted = {
        1: {"step": 1, "actor": "0", "action": "play", "status": "done"},
    }
    step_results, current = merge_timeline_with_sequence(
        full_seq,
        persisted,
        in_progress_step=2,
    )
    assert current == 2
    assert step_results[0]["status"] == "done"
    assert step_results[1]["status"] == "current"


async def _run_store_integration() -> None:
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    session_factory = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
    async with session_factory() as db_session:
        db_session.add(
            TestGroupModel(
                id="tg_test_001",
                app_id="app_test_001",
                name="test",
                status="running",
                role_count=3,
            )
        )
        await db_session.commit()

        store = TestGroupPlayStore(db_session)
        gid = "tg_test_001"
        full_seq = [
            {"step": 1, "actor": "0", "action": "play", "cards": ["A"]},
            {"step": 2, "actor": "1", "action": "play", "cards": ["B"]},
        ]

        await store.ensure_round_runtime(gid, scenario_index=0, deal_round_index=0, scenario_id="sc1")
        await store.upsert_timeline_step(
            gid,
            {
                "step": 1,
                "actor": "0",
                "action": "play",
                "command": "play",
                "cards": ["A"],
                "status": "done",
                "compare_result": "match",
            },
        )
        await store.upsert_setup_event(
            gid,
            method="enter_room",
            actor="0",
            device_id="dev1",
            session_id="s1",
        )

        snap = await store.build_runtime_step_results(gid, full_seq)
        assert len(snap["step_results"]) == 2
        assert snap["step_results"][0]["status"] == "done"
        assert snap["step_results"][1]["status"] == "pending"

        await store.archive_active_round(
            gid,
            scenario_index=0,
            deal_round_index=0,
            scenario_id="sc1",
            page_no=1,
            deal_round_no=1,
            rounds_per_scenario=1,
            status="completed",
            banker=0,
            init_hands={"0": ["A"]},
            bottom_cards=["X"],
            full_play_sequence=full_seq,
            current_step=1,
        )

        archived = await store.list_archived_run_records(gid)
        assert len(archived) == 1
        assert archived[0]["scenario_id"] == "sc1"
        assert len(archived[0]["step_results"]) == 2
        assert len(archived[0]["setup_events"]) == 1

        runtime_steps = await store.list_timeline_persisted(gid)
        assert runtime_steps == {}

        await store.clear_archive(gid)
        assert await store.list_archived_run_records(gid) == []

    await engine.dispose()


def test_play_store_runtime_archive_roundtrip():
    asyncio.run(_run_store_integration())
