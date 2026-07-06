"""
聊天 API 端点
- POST /send       非流式聊天
- POST /stream     流式 SSE 聊天
- POST /upload     携带附件聊天
- GET  /sessions   会话列表
- GET  /sessions/{id}/records  会话记录
"""

import asyncio
import concurrent.futures
import json
import logging
import time
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import StreamingResponse
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.database import AsyncSessionLocal, get_db
from app.schemas.chat import (
    ChatRecordSchema,
    ChatSessionSchema,
    ChatSendSchema,
    ChatFileSendSchema,
    ChatCaseImportSchema,
    ChatScenarioGenerateSchema,
    ChatMatchSetupGenerateSchema,
)
from app.services.chat_service import ChatService
from app.services.app_id_service import AppIdService
from app.services.document_service import DocumentService
from app.services.game_rule_service import GameRuleService
from app.services.test_case_service import TestCaseService
from app.services.card_type_service import card_type_service
from app.services.llm_config_factory import llm_config_from_model
from app.services.llm_service import LLMService
from app.services.model_config_service import ModelConfigService
from app.core.logging_config import get_llm_logger

router = APIRouter(prefix="/chat", tags=["chat"])
logger = logging.getLogger(__name__)


def _record_to_schema(obj) -> ChatRecordSchema:
    return ChatRecordSchema(
        id=obj.id,
        session_id=obj.session_id,
        role=obj.role,
        content=obj.content,
        tokens=obj.tokens or 0,
        latency_ms=obj.latency_ms or 0,
        created_at=obj.created_at.strftime("%Y-%m-%d %H:%M:%S") if obj.created_at else "",
    )


async def _prepare_llm(db: AsyncSession, app_id: str) -> tuple[LLMService, ChatService]:
    chat_svc = ChatService(db)
    model_svc = ModelConfigService(db)
    doc_svc = DocumentService(db)

    default_config = await model_svc.get_default()
    llm_config = llm_config_from_model(default_config)

    docs = await doc_svc.list_by_app(app_id)
    document_texts: list[str] = []
    for doc in docs:
        content = await doc_svc.read_content(doc.id)
        if content:
            chunks = DocumentService.chunk_text(content)
            document_texts.extend(chunks)

    llm_svc = LLMService(config=llm_config, document_texts=document_texts)
    get_llm_logger().info(
        "chat.prepare_llm app_id=%s model=%s api_key_set=%s doc_chunks=%d default_config=%s",
        app_id,
        llm_config.model,
        llm_config.is_valid,
        len(document_texts),
        default_config.name if default_config else "(none)",
    )
    return llm_svc, chat_svc


async def _prepare_llm_for_generation(db: AsyncSession, app_id: str) -> tuple[LLMService, ChatService]:
    """场景/用例批量生成：读超时对齐 llm_request_timeout，避免模型配置 60s 过短。"""
    llm_svc, chat_svc = await _prepare_llm(db, app_id)
    floor = int(settings.llm_request_timeout or 900)
    llm_svc.config.request_timeout = max(int(llm_svc.config.request_timeout or 0), floor)
    return llm_svc, chat_svc


def _is_per_tag_scenario_error(message: str) -> bool:
    """形如 [case_id:tag_id] ... 的为单标签失败，不应中断整次 SSE。"""
    text = (message or "").strip()
    if not text.startswith("["):
        return False
    inner = text[1:].split("]", 1)[0]
    return ":" in inner and bool(inner.strip())


async def _ensure_session(db: AsyncSession, app_id: str, session_id: Optional[str]):
    chat_svc = ChatService(db)
    app_svc = AppIdService(db)
    app = await app_svc.get_by_id(app_id)
    app_name = app.name if app else "未知应用"

    if session_id:
        session = await chat_svc.get_session(session_id)
        if not session:
            session = await chat_svc.create_session(app_id, title=f"{app_name} 会话")
    else:
        session = await chat_svc.create_session(app_id, title=f"{app_name} 会话")
    return session, chat_svc


# ==================== 非流式 ====================

@router.post("/send", response_model=ChatRecordSchema)
async def send_message(
    payload: ChatSendSchema,
    db: AsyncSession = Depends(get_db),
):
    session, chat_svc = await _ensure_session(db, payload.app_id, payload.session_id)
    await chat_svc.add_record(session.id, "user", payload.content)

    llm_svc, _ = await _prepare_llm(db, payload.app_id)

    get_llm_logger().info(
        "chat.send start session_id=%s app_id=%s prompt=%s",
        session.id,
        payload.app_id,
        (payload.content or "")[:240],
    )
    start = time.perf_counter()
    reply = await llm_svc.achat(payload.app_id, payload.content)
    latency_ms = int((time.perf_counter() - start) * 1000)

    bot_record = await chat_svc.add_record(session.id, "assistant", reply, tokens=len(reply), latency_ms=latency_ms)
    return _record_to_schema(bot_record)


# ==================== 流式 SSE ====================

@router.post("/stream")
async def stream_chat(payload: ChatSendSchema):
    """SSE 聊天：须先 yield 再跑 DB/LLM，避免 Depends(get_db) 与流式响应生命周期冲突导致连接挂死。"""

    async def event_generator():
        yield f"data: {json.dumps({'type': 'meta', 'phase': 'preparing'})}\n\n"

        async with AsyncSessionLocal() as db:
            try:
                app = await AppIdService(db).get_by_id(payload.app_id)
                if not app:
                    yield f"data: {json.dumps({'type': 'error', 'content': '应用不存在'})}\n\n"
                    return

                session, chat_svc = await _ensure_session(db, payload.app_id, payload.session_id)
                await chat_svc.add_record(session.id, "user", payload.content)
                yield f"data: {json.dumps({'type': 'meta', 'session_id': session.id, 'phase': 'generating'})}\n\n"

                llm_svc, _ = await _prepare_llm(db, payload.app_id)
                if not llm_svc.config.is_valid:
                    yield f"data: {json.dumps({'type': 'error', 'content': '缺少 API Key，请在「模型配置」中设置默认模型并填写 API Key'})}\n\n"
                    return
            except Exception as exc:
                logger.exception("chat.stream prepare failed app_id=%s", payload.app_id)
                yield f"data: {json.dumps({'type': 'error', 'content': str(exc)})}\n\n"
                return

            get_llm_logger().info(
                "chat.stream start session_id=%s app_id=%s prompt=%s",
                session.id,
                payload.app_id,
                (payload.content or "")[:240],
            )
            loop = asyncio.get_running_loop()
            start = time.perf_counter()
            tokens: list[str] = []
            queue: asyncio.Queue = asyncio.Queue()

            def _producer():
                try:
                    gen = llm_svc.chat_stream_with_thinking(payload.app_id, payload.content)
                    for phase, token in gen:
                        tokens.append(f"[{phase}]{token}")
                        loop.call_soon_threadsafe(queue.put_nowait, (phase, token))
                except Exception as e:
                    get_llm_logger().exception("chat.stream producer failed app_id=%s", payload.app_id)
                    loop.call_soon_threadsafe(queue.put_nowait, ("error", str(e)))
                finally:
                    loop.call_soon_threadsafe(queue.put_nowait, ("done", None))

            executor = concurrent.futures.ThreadPoolExecutor(max_workers=1)
            executor.submit(_producer)

            try:
                while True:
                    try:
                        kind, value = await asyncio.wait_for(queue.get(), timeout=20.0)
                    except asyncio.TimeoutError:
                        yield ": heartbeat\n\n"
                        continue
                    if kind in ("thinking", "answer"):
                        yield f"data: {json.dumps({'type': kind, 'content': value})}\n\n"
                    elif kind == "error":
                        yield f"data: {json.dumps({'type': 'error', 'content': value})}\n\n"
                        break
                    elif kind == "done":
                        break
            finally:
                executor.shutdown(wait=True)

            latency_ms = int((time.perf_counter() - start) * 1000)
            answer_tokens_raw = [t for t in tokens if t.startswith("[answer]")]
            full_content = "".join([t[len("[answer]"):] for t in answer_tokens_raw])

            record = await chat_svc.add_record(
                session.id, "assistant", full_content, tokens=len(full_content), latency_ms=latency_ms,
            )
            yield f"data: {json.dumps({'type': 'done', 'session_id': session.id, 'record_id': record.id, 'full_content': full_content, 'latency_ms': latency_ms})}\n\n"

    return StreamingResponse(
        event_generator(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "X-Accel-Buffering": "no",
            "Connection": "keep-alive",
        },
    )


# ==================== 文件上传聊天 ====================

@router.post("/upload")
async def upload_chat(
    payload: ChatFileSendSchema,
    db: AsyncSession = Depends(get_db),
):
    session, chat_svc = await _ensure_session(db, payload.app_id, payload.session_id)

    full_user_msg = payload.content
    if payload.file_content:
        file_hint = f"\n\n[附件: {payload.file_name}]\n{payload.file_content}"
        full_user_msg += file_hint

    await chat_svc.add_record(session.id, "user", full_user_msg)

    llm_svc, _ = await _prepare_llm(db, payload.app_id)

    start = time.perf_counter()
    reply = await llm_svc.achat(payload.app_id, full_user_msg)
    latency_ms = int((time.perf_counter() - start) * 1000)

    bot_record = await chat_svc.add_record(session.id, "assistant", reply, tokens=len(reply), latency_ms=latency_ms)
    return _record_to_schema(bot_record)


# ==================== 测试用例生成 ====================

@router.post("/generate-cases")
async def generate_test_cases(
    payload: ChatSendSchema,
    db: AsyncSession = Depends(get_db),
):
    """
    三路并行生成测试用例：正向 + 逆向 + 边界
    SSE 事件 type: meta/active/follow/special/done/error
    """
    app = await AppIdService(db).get_by_id(payload.app_id)
    if not app:
        raise HTTPException(status_code=404, detail="应用不存在")

    async def event_generator():
        yield f"data: {json.dumps({'type': 'meta', 'phase': 'preparing'})}\n\n"

        try:
            llm_svc, _ = await _prepare_llm_for_generation(db, payload.app_id)
            if not llm_svc.config.is_valid:
                yield f"data: {json.dumps({'type': 'error', 'content': '缺少 API Key，请在「模型配置」中设置默认模型并填写 API Key'})}\n\n"
                return

            rule_svc = GameRuleService(db)
            rules = await rule_svc.list_by_app(payload.app_id)
            rules_text_parts: list[str] = []
            for r in rules:
                rules_text_parts.append(f"### {r.rule_name}\n{r.content or '(无内容)'}")
            rules_text = "\n\n".join(rules_text_parts) if rules_text_parts else ""
        except Exception as exc:
            logger.exception("generate-cases prepare failed app_id=%s", payload.app_id)
            yield f"data: {json.dumps({'type': 'error', 'content': str(exc)})}\n\n"
            return

        logger.info(
            "generate-cases started app_id=%s rules_chars=%d hint_len=%d",
            payload.app_id,
            len(rules_text),
            len(payload.hint or ""),
        )
        yield f"data: {json.dumps({'type': 'meta', 'phase': 'generating'})}\n\n"

        loop = asyncio.get_running_loop()
        q: asyncio.Queue = asyncio.Queue()

        def _producer():
            try:
                gen = llm_svc.generate_test_cases_parallel(
                    payload.app_id,
                    rules_text,
                    payload.hint or "",
                )
                for label, token in gen:
                    loop.call_soon_threadsafe(q.put_nowait, (label, token))
            except Exception as e:
                loop.call_soon_threadsafe(q.put_nowait, ("error", str(e)))

        executor = concurrent.futures.ThreadPoolExecutor(max_workers=1)
        executor.submit(_producer)

        while True:
            try:
                kind, value = await asyncio.wait_for(q.get(), timeout=20.0)
            except asyncio.TimeoutError:
                yield ": heartbeat\n\n"
                continue
            if kind == "error":
                yield f"data: {json.dumps({'type': 'error', 'content': value})}\n\n"
                break
            elif kind == "done":
                logger.info("generate-cases finished app_id=%s", payload.app_id)
                yield f"data: {json.dumps({'type': 'done'})}\n\n"
                break
            else:
                yield f"data: {json.dumps({'type': kind, 'content': value})}\n\n"

        executor.shutdown(wait=True)

    return StreamingResponse(
        event_generator(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "X-Accel-Buffering": "no",
            "Connection": "keep-alive",
        },
    )


# ==================== 会话管理 ====================

@router.get("/sessions", response_model=list)
async def list_sessions(app_id: str, db: AsyncSession = Depends(get_db)):
    svc = ChatService(db)
    sessions = await svc.list_sessions_by_app(app_id)
    return [
        ChatSessionSchema(
            id=s.id, app_id=s.app_id, title=s.title,
            created_at=s.created_at.strftime("%Y-%m-%d %H:%M:%S") if s.created_at else "",
        )
        for s in sessions
    ]


@router.get("/sessions/{session_id}/records", response_model=list[ChatRecordSchema])
async def list_records(session_id: str, db: AsyncSession = Depends(get_db)):
    svc = ChatService(db)
    records = await svc.list_records(session_id)
    return [_record_to_schema(r) for r in records]


# ==================== 测试场景生成 ====================

_CARD_TYPE_KEYWORDS = {
    "single_series": ["单顺", "顺子"],
    "couple_series": ["双顺", "连对"],
    "triple_series": ["飞机"],
    "rocket": ["火箭", "王炸"],
    "bomb": ["炸弹"],
    "four": ["四张", "四带"],
    "triple": ["三张", "三带", "三代"],
    "couple": ["一对", "对子"],
    "single": ["单张"],
}


def _infer_card_type_from_test_case(title: str, prompt: str, tags: list) -> tuple:
    """从用例文本推断牌型 type，供拉取样例。"""
    blob = f"{title} {prompt} {' '.join(str(t) for t in (tags or []))}"
    for card_type, keywords in _CARD_TYPE_KEYWORDS.items():
        for kw in keywords:
            if kw in blob:
                minor = None
                if card_type == "triple":
                    if "三带二" in blob or "带二" in blob or "minor_size=2" in blob:
                        minor = 2
                    elif "三带一" in blob or "带一" in blob or "minor_size=1" in blob:
                        minor = 1
                if card_type == "four":
                    if "四带两对" in blob or "minor_size=4" in blob:
                        minor = 4
                    elif "四带" in blob:
                        minor = 2
                return card_type, minor
    return "single", None


@router.post("/generate-scenario")
async def generate_test_scenario(
    payload: ChatScenarioGenerateSchema,
    db: AsyncSession = Depends(get_db),
):
    """
    两阶段生成测试场景（SSE）：
    1. Planner（串联）：每条用例拆解 boundary_tags 边界标签列表
    2. Builder（并发）：每个标签生成 1 条多手牌对战场景 JSON

    事件 type: meta / planner / progress / scenario / done / error
    最多 3 条测试用例。
    """
    case_ids = list(dict.fromkeys(payload.test_case_ids or []))
    if not case_ids:
        raise HTTPException(status_code=400, detail="请至少选择一条测试用例")
    if len(case_ids) > 3:
        raise HTTPException(status_code=400, detail="最多同时选择 3 条测试用例生成场景")

    tc_svc = TestCaseService(db)
    test_cases_payload: list[dict] = []
    for cid in case_ids:
        test_case = await tc_svc.get_by_id(cid)
        if not test_case:
            raise HTTPException(status_code=404, detail=f"测试用例不存在: {cid}")
        if test_case.app_id != payload.app_id:
            raise HTTPException(status_code=400, detail="测试用例与当前应用不匹配")
        card_type, minor_size = _infer_card_type_from_test_case(
            test_case.title or "",
            test_case.prompt or "",
            test_case.tags or [],
        )
        examples = card_type_service.format_samples_text(card_type, minor_size=minor_size, limit=8)
        test_cases_payload.append({
            "id": test_case.id,
            "title": test_case.title,
            "prompt": test_case.prompt,
            "expected": test_case.expected,
            "tags": test_case.tags or [],
            "card_type_examples": examples,
        })

    llm_svc, _ = await _prepare_llm_for_generation(db, payload.app_id)
    app = await AppIdService(db).get_by_id(payload.app_id)
    app_deck_context = None
    if app:
        from app.schemas.deck_config import deck_config_from_app

        app_deck_context = {
            "deck_config": deck_config_from_app(app).model_dump(),
            "role_count": int(app.role_count or 3),
        }
    rule_svc = GameRuleService(db)
    rules = await rule_svc.list_by_app(payload.app_id)
    rules_text_parts: list[str] = []
    for r in rules:
        rules_text_parts.append(f"### {r.rule_name}\n{r.content or '(无内容)'}")
    rules_text = "\n\n".join(rules_text_parts) if rules_text_parts else ""

    async def event_generator():
        loop = asyncio.get_running_loop()
        q: asyncio.Queue = asyncio.Queue()
        total_tasks = 0

        def _producer():
            try:
                gen = llm_svc.generate_test_scenarios_batch_parallel(
                    rules_text,
                    test_cases_payload,
                    payload.hint or "",
                    payload.match_setup_config,
                    app_deck_context,
                )
                for label, token in gen:
                    loop.call_soon_threadsafe(q.put_nowait, (label, token))
            except Exception as e:
                loop.call_soon_threadsafe(q.put_nowait, ("error", str(e)))

        executor = concurrent.futures.ThreadPoolExecutor(max_workers=1)
        executor.submit(_producer)

        yield f"data: {json.dumps({'type': 'meta', 'total': 0, 'case_count': len(test_cases_payload), 'phase': 'planning'})}\n\n"

        while True:
            try:
                kind, value = await asyncio.wait_for(q.get(), timeout=20.0)
            except asyncio.TimeoutError:
                yield ": heartbeat\n\n"
                continue
            if kind == "error":
                if _is_per_tag_scenario_error(str(value)):
                    yield f"data: {json.dumps({'type': 'tag_error', 'content': value})}\n\n"
                else:
                    yield f"data: {json.dumps({'type': 'error', 'content': value})}\n\n"
            elif kind == "meta_total":
                total_tasks = int(value) if str(value).isdigit() else 0
                yield f"data: {json.dumps({'type': 'meta', 'total': total_tasks, 'case_count': len(test_cases_payload), 'phase': 'building'})}\n\n"
            elif kind == "match_setup":
                yield f"data: {json.dumps({'type': 'match_setup', 'content': value})}\n\n"
            elif kind == "planner":
                try:
                    planner_payload = json.loads(value)
                except json.JSONDecodeError:
                    planner_payload = {"tags": []}
                yield f"data: {json.dumps({'type': 'planner', **planner_payload})}\n\n"
            elif kind == "progress":
                parts = str(value).split("/")
                completed = int(parts[0]) if parts and parts[0].isdigit() else 0
                total = int(parts[1]) if len(parts) > 1 and parts[1].isdigit() else total_tasks
                yield f"data: {json.dumps({'type': 'progress', 'completed': completed, 'total': total})}\n\n"
            elif kind == "done":
                yield f"data: {json.dumps({'type': 'done', 'total': total_tasks or int(value or 0)})}\n\n"
                break
            elif ":" in kind:
                case_id, variant = kind.split(":", 1)
                yield f"data: {json.dumps({'type': 'scenario', 'test_case_id': case_id, 'variant': variant, 'content': value})}\n\n"

        executor.shutdown(wait=True)

    return StreamingResponse(
        event_generator(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "X-Accel-Buffering": "no",
            "Connection": "keep-alive",
        },
    )


# ==================== 对局前置初始化 ====================

@router.post("/generate-match-setup")
async def generate_match_setup(
    payload: ChatMatchSetupGenerateSchema,
    db: AsyncSession = Depends(get_db),
):
    """
    根据主角/配角两套操作模版，生成对局前置初始化 JSON（非流式）。
    适用于斗地主、双扣、麻将等——通过 match_setup_config 配置具体操作池。
    """
    llm_svc, _ = await _prepare_llm_for_generation(db, payload.app_id)
    rule_svc = GameRuleService(db)
    rules = await rule_svc.list_by_app(payload.app_id)
    rules_text_parts: list[str] = []
    for r in rules:
        rules_text_parts.append(f"### {r.rule_name}\n{r.content or '(无内容)'}")
    rules_text = "\n\n".join(rules_text_parts) if rules_text_parts else ""

    try:
        raw = llm_svc.generate_match_setup(
            rules_text,
            payload.match_setup_config,
            payload.hint or "",
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc

    return {"content": raw}


# ==================== 测试用例导入 ====================

@router.post("/import-test-cases")
async def import_test_cases(
    payload: ChatCaseImportSchema,
    db: AsyncSession = Depends(get_db),
):
    """将AI生成的测试用例批量导入数据库"""
    app = await AppIdService(db).get_by_id(payload.app_id)
    if not app:
        raise HTTPException(status_code=404, detail="应用不存在，请先在右侧选择测试应用")

    if not payload.items:
        raise HTTPException(status_code=400, detail="没有可导入的测试用例")

    svc = TestCaseService(db)
    data = []
    for item in payload.items:
        title = (item.get("title") or "").strip()
        if not title:
            title = "测试用例"
        scenario = (item.get("scenario") or "").strip()
        prompt = (item.get("prompt") or scenario or title).strip()
        expected = (item.get("expected") or item.get("expectedOutput") or "").strip()
        tags = item.get("tags") or []
        if item.get("tab") and item.get("tab") not in tags:
            tags = list(tags) + [str(item.get("tab"))]
        data.append({
            "app_id": payload.app_id,
            "title": title[:256],
            "prompt": prompt,
            "expected": expected,
            "priority": int(item.get("priority", 0) or 0),
            "tags": tags,
        })
    objs = await svc.batch_create(data)
    return {"imported": len(objs), "ids": [o.id for o in objs]}