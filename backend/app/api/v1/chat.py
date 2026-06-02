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
import time
from typing import Optional

from fastapi import APIRouter, Depends
from fastapi.responses import StreamingResponse
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.schemas.chat import ChatRecordSchema, ChatSessionSchema, ChatSendSchema, ChatFileSendSchema
from app.services.chat_service import ChatService
from app.services.app_id_service import AppIdService
from app.services.game_rule_service import GameRuleService
from app.services.llm_service import LLMConfig, LLMService

router = APIRouter(prefix="/chat", tags=["chat"])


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
    llm_config = LLMConfig()
    if default_config and default_config.api_key:
        llm_config = LLMConfig(
            api_key=default_config.api_key,
            model=default_config.model,
            base_url=default_config.base_url,
            temperature=default_config.temperature or 0.5,
            max_tokens=default_config.max_tokens or 128000,
        )

    docs = await doc_svc.list_by_app(app_id)
    document_texts: list[str] = []
    for doc in docs:
        content = await doc_svc.read_content(doc.id)
        if content:
            chunks = DocumentService.chunk_text(content)
            document_texts.extend(chunks)

    return LLMService(config=llm_config, document_texts=document_texts), chat_svc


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

    start = time.perf_counter()
    reply = await llm_svc.achat(payload.app_id, payload.content)
    latency_ms = int((time.perf_counter() - start) * 1000)

    bot_record = await chat_svc.add_record(session.id, "assistant", reply, tokens=len(reply), latency_ms=latency_ms)
    return _record_to_schema(bot_record)


# ==================== 流式 SSE ====================

@router.post("/stream")
async def stream_chat(
    payload: ChatSendSchema,
    db: AsyncSession = Depends(get_db),
):
    session, chat_svc = await _ensure_session(db, payload.app_id, payload.session_id)
    await chat_svc.add_record(session.id, "user", payload.content)

    llm_svc, _ = await _prepare_llm(db, payload.app_id)

    async def event_generator():
        loop = asyncio.get_running_loop()
        start = time.perf_counter()
        tokens: list[str] = []

        # 先发 meta
        yield f"data: {json.dumps({'type': 'meta', 'session_id': session.id})}\n\n"

        # 用 ThreadPoolExecutor + Queue 实现跨线程流式
        queue: asyncio.Queue = asyncio.Queue()

        def _producer():
            try:
                gen = llm_svc.chat_stream_with_thinking(payload.app_id, payload.content)
                for phase, token in gen:
                    # phase is "thinking" or "answer"
                    tokens.append(f"[{phase}]{token}")
                    loop.call_soon_threadsafe(queue.put_nowait, (phase, token))
            except Exception as e:
                loop.call_soon_threadsafe(queue.put_nowait, ("error", str(e)))
            finally:
                loop.call_soon_threadsafe(queue.put_nowait, ("done", None))

        executor = concurrent.futures.ThreadPoolExecutor(max_workers=1)
        executor.submit(_producer)

        while True:
            kind, value = await queue.get()
            if kind in ("thinking", "answer"):
                yield f"data: {json.dumps({'type': kind, 'content': value})}\n\n"
            elif kind == "error":
                yield f"data: {json.dumps({'type': 'error', 'content': value})}\n\n"
                break
            elif kind == "done":
                break

        executor.shutdown(wait=True)
        latency_ms = int((time.perf_counter() - start) * 1000)
        # 只取 answer 阶段的 token 作为完整回复入库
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
    根据该 AppID 绑定的游戏规则 + 全量牌型数据，生成测试用例 Markdown 表格，流式 SSE 返回。
    """
    llm_svc, _ = await _prepare_llm(db, payload.app_id)

    # 加载该 AppID 绑定的游戏规则
    rule_svc = GameRuleService(db)
    rules = await rule_svc.list_by_app(payload.app_id)
    rules_text_parts: list[str] = []
    for r in rules:
        rules_text_parts.append(f"### {r.rule_name}\n{r.content or '(无内容)'}")
    rules_text = "\n\n".join(rules_text_parts) if rules_text_parts else ""

    async def event_generator():
        loop = asyncio.get_running_loop()
        queue: asyncio.Queue = asyncio.Queue()

        def _producer():
            try:
                gen = llm_svc.generate_test_cases_stream(payload.app_id, rules_text)
                for phase, token in gen:
                    loop.call_soon_threadsafe(queue.put_nowait, (phase, token))
            except Exception as e:
                loop.call_soon_threadsafe(queue.put_nowait, ("error", str(e)))
            finally:
                loop.call_soon_threadsafe(queue.put_nowait, ("done", None))

        executor = concurrent.futures.ThreadPoolExecutor(max_workers=1)
        executor.submit(_producer)

        while True:
            kind, value = await queue.get()
            if kind in ("thinking", "answer"):
                yield f"data: {json.dumps({'type': kind, 'content': value})}\n\n"
            elif kind == "error":
                yield f"data: {json.dumps({'type': 'error', 'content': value})}\n\n"
                break
            elif kind == "done":
                yield f"data: {json.dumps({'type': 'done'})}\n\n"
                break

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