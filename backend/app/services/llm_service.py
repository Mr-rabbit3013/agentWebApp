"""
LangChain RAG + Memory 核心聊天服务
- 使用 ChatTongyi 直连 DashScope 原生 API
- 每个 app_id 维护独立的对话记忆
- 从文档管理模块加载文本构建 FAISS 向量库
- 提示词统一由 app.core.prompts 模块管理
- 支持流式打字机效果 + thinking/answer 两阶段输出
- 测试用例生成：正向/逆向/边界 三路并行
"""
from __future__ import annotations

import asyncio
import json
import logging
import threading
import queue
import time
from contextlib import contextmanager
from concurrent.futures import ThreadPoolExecutor
from typing import Optional, Generator, Literal

from langchain_community.chat_models import ChatTongyi
from langchain_community.embeddings import DashScopeEmbeddings
from langchain_community.vectorstores import FAISS
from langchain_core.messages import HumanMessage, SystemMessage, AIMessage, BaseMessage
from langchain_openai import ChatOpenAI

from app.core.config import settings
from app.core.logging_config import get_llm_logger
from app.schemas.match_setup import normalize_match_setup_config
from app.core.prompts import (
    build_system_prompt,
    build_thinking_messages,
    build_active_prompt,
    build_follow_prompt,
    build_special_prompt,
    build_scenario_planner_messages,
    build_scenario_build_messages,
    build_scenario_variant_prompt,
    build_match_setup_messages,
    parse_scenario_planner_output,
    parse_scenario_build_output,
    fallback_boundary_tags,
    ACTIVE_USER_TEMPLATE,
    FOLLOW_USER_TEMPLATE,
    SPECIAL_USER_TEMPLATE,
    CSV_HEADER,
)

# ---- 全局会话级缓存 ----
_session_cache: dict[str, dict] = {}
_cache_lock = threading.Lock()

RETRIEVAL_K = 4
MAX_HISTORY = 20
SCENARIO_BUILD_MAX_WORKERS = 8
SCENARIO_LLM_RETRIES = 2
SCENARIO_BUILD_VALIDATION_RETRIES = 3
_LOG_PREVIEW = 240
_CHUNK_LOG_EVERY = 25
_STREAM_WAIT_HEARTBEAT_SEC = 5.0


def _logger() -> logging.Logger:
    return get_llm_logger()


def _preview(text: str, limit: int = _LOG_PREVIEW) -> str:
    s = (text or "").replace("\r", "").replace("\n", "\\n").strip()
    if len(s) <= limit:
        return s
    return f"{s[:limit]}...(+{len(s) - limit} chars)"


def _mask_api_key(key: str) -> str:
    k = (key or "").strip()
    if not k:
        return "(empty)"
    if len(k) <= 8:
        return "***"
    return f"{k[:4]}...{k[-4:]}"


def _config_brief(config: "LLMConfig") -> str:
    provider = "openai-compat" if (config.base_url or "").strip() else "tongyi-native"
    return (
        f"model={config.model} provider={provider} "
        f"timeout={config.request_timeout}s key={_mask_api_key(config.api_key)}"
    )


@contextmanager
def _llm_trace(op: str, **fields: object):
    """非流式调用：记录开始/结束/异常与耗时。"""
    ctx = " ".join(f"{k}={v}" for k, v in fields.items())
    log = _logger()
    log.info("-> %s %s", op, ctx)
    started = time.perf_counter()
    try:
        yield
    except Exception:
        log.exception("<- %s FAILED %.0fms %s", op, (time.perf_counter() - started) * 1000, ctx)
        raise
    else:
        log.info("<- %s OK %.0fms %s", op, (time.perf_counter() - started) * 1000, ctx)


@contextmanager
def _stream_wait_heartbeat(phase: str, app_id: str):
    """流式调用阻塞等待首个 chunk 时，每 5s 打一条心跳日志。"""
    log = _logger()
    stop = threading.Event()

    def _beat() -> None:
        waited_sec = 0
        while not stop.wait(_STREAM_WAIT_HEARTBEAT_SEC):
            waited_sec += int(_STREAM_WAIT_HEARTBEAT_SEC)
            log.warning(
                "stream_%s WAITING app_id=%s still_no_chunk waited_sec=%d (blocked on llm.stream)",
                phase,
                app_id,
                waited_sec,
            )

    thread = threading.Thread(target=_beat, daemon=True, name=f"llm-wait-{phase}-{app_id[:8]}")
    thread.start()
    try:
        yield
    finally:
        stop.set()
        thread.join(timeout=0.3)


def _describe_raw_content(content) -> str:
    if content is None:
        return "None"
    if isinstance(content, str):
        return f"str(len={len(content)}) {_preview(content, 80)}"
    if isinstance(content, list):
        try:
            sample = json.dumps(content[:3], ensure_ascii=False, default=str)
        except TypeError:
            sample = str(content[:3])
        return f"list(len={len(content)}) {_preview(sample, 120)}"
    return f"{type(content).__name__} {_preview(str(content), 120)}"


def _describe_chunk(chunk: object, index: int) -> str:
    content = getattr(chunk, "content", None)
    parts = [f"#{index}", f"content={_describe_raw_content(content)}"]
    additional = getattr(chunk, "additional_kwargs", None) or {}
    if additional:
        try:
            parts.append(f"additional={_preview(json.dumps(additional, ensure_ascii=False, default=str), 100)}")
        except TypeError:
            parts.append(f"additional={_preview(str(additional), 100)}")
    response_meta = getattr(chunk, "response_metadata", None) or {}
    if response_meta:
        try:
            parts.append(f"meta={_preview(json.dumps(response_meta, ensure_ascii=False, default=str), 100)}")
        except TypeError:
            parts.append(f"meta={_preview(str(response_meta), 100)}")
    chunk_type = type(chunk).__name__
    return f"type={chunk_type} " + " ".join(parts)


def _summarize_messages(messages: list[BaseMessage], limit: int = 4) -> str:
    parts: list[str] = []
    for msg in messages[:limit]:
        role = msg.__class__.__name__
        text = getattr(msg, "content", "") or ""
        parts.append(f"{role}({_preview(str(text), 60)})")
    if len(messages) > limit:
        parts.append(f"...+{len(messages) - limit} more")
    return "; ".join(parts)


def _iter_llm_stream(
    *,
    phase: str,
    app_id: str,
    llm: object,
    messages: list[BaseMessage],
) -> Generator[str, None, None]:
    """
    包装 llm.stream：记录首包等待、空 chunk、进度与结束统计。
    yield 归一化后的文本 token（可能多字符）。
    """
    log = _logger()
    total_chars = 0
    system_chars = sum(len(str(getattr(m, "content", "") or "")) for m in messages)
    log.info(
        "stream_%s BEGIN app_id=%s msg_count=%d prompt_chars=%d messages=[%s]",
        phase,
        app_id,
        len(messages),
        system_chars,
        _summarize_messages(messages),
    )

    started = time.perf_counter()
    chunk_index = 0
    empty_chunks = 0
    first_chunk_ms: float | None = None

    with _stream_wait_heartbeat(phase, app_id):
        log.info("stream_%s CALL llm.stream app_id=%s ...", phase, app_id)
        try:
            stream_iter = llm.stream(messages)
        except Exception:
            log.exception(
                "stream_%s llm.stream() raised BEFORE first chunk app_id=%s elapsed_ms=%.0f",
                phase,
                app_id,
                (time.perf_counter() - started) * 1000,
            )
            raise
        log.info("stream_%s iterator_created app_id=%s awaiting_first_chunk", phase, app_id)

        for chunk in stream_iter:
            now = time.perf_counter()
            if chunk_index == 0:
                first_chunk_ms = (now - started) * 1000
                log.info(
                    "stream_%s FIRST_CHUNK app_id=%s wait_ms=%.0f %s",
                    phase,
                    app_id,
                    first_chunk_ms,
                    _describe_chunk(chunk, 0),
                )
            elif chunk_index % _CHUNK_LOG_EVERY == 0:
                log.info(
                    "stream_%s PROGRESS app_id=%s chunks=%d empty=%d text_chars=%d elapsed_ms=%.0f",
                    phase,
                    app_id,
                    chunk_index,
                    empty_chunks,
                    total_chars,
                    (now - started) * 1000,
                )

            token = _normalize_stream_chunk(getattr(chunk, "content", None))
            if not token:
                empty_chunks += 1
                if empty_chunks <= 8 or empty_chunks % 40 == 0:
                    log.warning(
                        "stream_%s EMPTY_CHUNK app_id=%s %s",
                        phase,
                        app_id,
                        _describe_chunk(chunk, chunk_index),
                    )
            else:
                total_chars += len(token)
                if chunk_index < 3:
                    log.info(
                        "stream_%s SAMPLE app_id=%s chunk=%d text=%s",
                        phase,
                        app_id,
                        chunk_index,
                        _preview(token, 80),
                    )
                yield token

            chunk_index += 1

    elapsed_ms = (time.perf_counter() - started) * 1000
    if chunk_index == 0:
        log.warning(
            "stream_%s ZERO_CHUNKS app_id=%s elapsed_ms=%.0f "
            "(stream ended with no chunks — check model/base_url/streaming support)",
            phase,
            app_id,
            elapsed_ms,
        )
    else:
        log.info(
            "stream_%s END app_id=%s chunks=%d empty=%d text_chars=%d first_chunk_ms=%s total_ms=%.0f",
            phase,
            app_id,
            chunk_index,
            empty_chunks,
            total_chars,
            f"{first_chunk_ms:.0f}" if first_chunk_ms is not None else "n/a",
            elapsed_ms,
        )


def _is_retryable_llm_error(exc: Exception) -> bool:
    msg = str(exc).lower()
    return (
        "timeout" in msg
        or "timed out" in msg
        or "429" in msg
        or "rate limit" in msg
        or "too many" in msg
    )


def _normalize_stream_chunk(content) -> str:
    """LangChain 流式 chunk.content 可能是 str 或 list，统一转为文本。"""
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts: list[str] = []
        for item in content:
            if isinstance(item, str):
                parts.append(item)
            elif isinstance(item, dict):
                if item.get("type") == "text":
                    parts.append(str(item.get("text") or ""))
                elif "text" in item:
                    parts.append(str(item.get("text") or ""))
        return "".join(parts)
    if content is None:
        return ""
    return str(content)


def _normalize_invoke_content(content) -> str:
    """invoke 返回的 content 可能是 str / list，与流式 chunk 统一处理。"""
    if isinstance(content, str):
        return content
    return _normalize_stream_chunk(content)


def normalize_openai_base_url(base_url: str) -> str:
    """规范化 OpenAI 兼容 Base URL（修正 DashScope 常见误填）。"""
    url = (base_url or settings.llm_base_url or "").strip().rstrip("/")
    if not url:
        return settings.llm_base_url.rstrip("/")
    if "dashscope.aliyuncs.com" not in url:
        return url
    if url.endswith("/v1a"):
        url = url[:-1]
    if url.endswith("/api/v1"):
        return "https://dashscope.aliyuncs.com/compatible-mode/v1"
    if "/compatible-mode/" not in url:
        return "https://dashscope.aliyuncs.com/compatible-mode/v1"
    return url


class LLMConfig:
    def __init__(
        self,
        api_key: str = "",
        model: str = "",
        base_url: str = "",
        temperature: float = 0.5,
        max_tokens: int = 128000,
        request_timeout: int = 0,
    ):
        self.api_key = api_key or settings.dashscope_api_key
        self.model = model or settings.llm_model
        self.base_url = base_url or settings.llm_base_url
        self.temperature = temperature
        self.max_tokens = max_tokens
        self.request_timeout = request_timeout or settings.llm_request_timeout

    @property
    def is_valid(self) -> bool:
        return bool(self.api_key)


class LLMService:
    def __init__(self, config: LLMConfig, document_texts: Optional[list[str]] = None):
        self.config = config
        self.document_texts = document_texts or []
        _logger().info(
            "LLMService init %s doc_chunks=%d",
            _config_brief(config),
            len(self.document_texts),
        )

    def _create_llm(self, streaming: bool = False):
        if not self.config.is_valid:
            _logger().error("create_llm rejected: missing API key %s", _config_brief(self.config))
            raise ValueError("缺少 API Key，请在「模型配置」中设置默认模型并填写 API Key")

        base_url = normalize_openai_base_url(self.config.base_url)
        timeout = self.config.request_timeout or settings.llm_request_timeout
        provider = "openai-compat" if base_url else "tongyi-native"
        _logger().info(
            "create_llm provider=%s streaming=%s %s",
            provider,
            streaming,
            _config_brief(self.config),
        )

        # DashScope compatible-mode / 自定义 OpenAI 兼容网关
        if base_url:
            return ChatOpenAI(
                api_key=self.config.api_key,
                model=self.config.model,
                base_url=base_url,
                temperature=self.config.temperature,
                max_tokens=self.config.max_tokens,
                timeout=timeout,
                streaming=streaming,
            )

        # 无 base_url 时回退 DashScope 原生 Tongyi SDK
        model_kwargs: dict = {}
        if self.config.max_tokens and self.config.max_tokens > 0:
            model_kwargs["max_tokens"] = self.config.max_tokens
        if timeout > 0:
            model_kwargs["request_timeout"] = timeout
        return ChatTongyi(
            dashscope_api_key=self.config.api_key,
            model_name=self.config.model,
            temperature=self.config.temperature,
            top_p=0.8,
            streaming=streaming,
            model_kwargs=model_kwargs if model_kwargs else {},
        )

    def _create_embeddings(self) -> DashScopeEmbeddings:
        return DashScopeEmbeddings(
            model=settings.embedding_model,
            dashscope_api_key=self.config.api_key,
        )

    def _build_vector_store(self) -> Optional[FAISS]:
        if not self.document_texts:
            return None
        _logger().info("build_vector_store chunks=%d embedding=%s", len(self.document_texts), settings.embedding_model)
        embeddings = self._create_embeddings()
        return FAISS.from_texts(self.document_texts, embeddings)

    def _get_or_create_session(self, app_id: str) -> dict:
        with _cache_lock:
            if app_id in _session_cache:
                session = _session_cache[app_id]
                _logger().debug("session cache hit app_id=%s history_len=%d", app_id, len(session.get("history") or []))
                return session
            vector_store = self._build_vector_store()
            session = {"history": [], "vector_store": vector_store}
            _session_cache[app_id] = session
            _logger().info(
                "session created app_id=%s vector_store=%s",
                app_id,
                "yes" if vector_store else "no",
            )
            return session

    def _build_messages(self, app_id: str, user_message: str) -> list[BaseMessage]:
        session = self._get_or_create_session(app_id)
        history: list[BaseMessage] = session["history"]
        vector_store: Optional[FAISS] = session.get("vector_store")
        context = ""
        if vector_store:
            docs = vector_store.similarity_search(user_message, k=RETRIEVAL_K)
            context = "\n\n".join([d.page_content for d in docs])
            _logger().info(
                "rag retrieve app_id=%s hits=%d context_chars=%d",
                app_id,
                len(docs),
                len(context),
            )
        system_prompt = build_system_prompt(context)
        messages: list[BaseMessage] = [SystemMessage(content=system_prompt)]
        recent = history[-MAX_HISTORY:] if len(history) > MAX_HISTORY else history
        messages.extend(recent)
        messages.append(HumanMessage(content=user_message))
        _logger().info(
            "build_messages app_id=%s history=%d total_msgs=%d user=%s",
            app_id,
            len(history),
            len(messages),
            _preview(user_message),
        )
        return messages

    def _save_to_history(self, app_id: str, user_message: str, ai_content: str):
        session = self._get_or_create_session(app_id)
        session["history"].append(HumanMessage(content=user_message))
        session["history"].append(AIMessage(content=ai_content))

    def chat(self, app_id: str, user_message: str) -> str:
        _logger().info("chat start app_id=%s prompt=%s", app_id, _preview(user_message))
        answer_tokens: list[str] = []
        for phase, token in self.chat_stream_with_thinking(app_id, user_message):
            if phase == "answer":
                answer_tokens.append(token)
        reply = "".join(answer_tokens)
        _logger().info("chat done app_id=%s answer_chars=%d", app_id, len(reply))
        return reply

    async def achat(self, app_id: str, user_message: str) -> str:
        _logger().info("achat dispatch app_id=%s prompt=%s", app_id, _preview(user_message))
        loop = asyncio.get_running_loop()
        return await loop.run_in_executor(None, self.chat, app_id, user_message)

    def chat_stream_with_thinking(
        self, app_id: str, user_message: str
    ) -> Generator[tuple[Literal["thinking", "answer"], str], None, None]:
        log = _logger()
        started = time.perf_counter()
        log.info("-> chat_stream app_id=%s prompt=%s", app_id, _preview(user_message))
        try:
            llm = self._create_llm(streaming=True)
            thinking_system, thinking_user = build_thinking_messages(user_message)
            log.info(
                "chat_stream thinking_prompt app_id=%s system_chars=%d user_chars=%d user=%s",
                app_id,
                len(thinking_system or ""),
                len(thinking_user or ""),
                _preview(thinking_user or ""),
            )

            thinking_chars = 0
            thinking_yield_chars = 0
            log.info("chat_stream >>> enter THINKING phase app_id=%s", app_id)
            for token in _iter_llm_stream(
                phase="thinking",
                app_id=app_id,
                llm=llm,
                messages=[SystemMessage(content=thinking_system), HumanMessage(content=thinking_user)],
            ):
                thinking_chars += len(token)
                for ch in token:
                    thinking_yield_chars += 1
                    yield ("thinking", ch)
            log.info(
                "chat_stream <<< leave THINKING phase app_id=%s text_chars=%d yield_chars=%d",
                app_id,
                thinking_chars,
                thinking_yield_chars,
            )

            if thinking_chars == 0:
                log.warning(
                    "chat_stream THINKING_EMPTY app_id=%s — no text from thinking stream, continuing to answer",
                    app_id,
                )

            messages = self._build_messages(app_id, user_message)
            raw_tokens: list[str] = []
            answer_yield_chars = 0
            log.info("chat_stream >>> enter ANSWER phase app_id=%s msg_count=%d", app_id, len(messages))
            for token in _iter_llm_stream(
                phase="answer",
                app_id=app_id,
                llm=llm,
                messages=messages,
            ):
                raw_tokens.append(token)
                for ch in token:
                    answer_yield_chars += 1
                    yield ("answer", ch)
            completed = "".join(raw_tokens)
            log.info(
                "chat_stream <<< leave ANSWER phase app_id=%s text_chars=%d yield_chars=%d",
                app_id,
                len(completed),
                answer_yield_chars,
            )

            if not completed.strip():
                log.warning(
                    "chat_stream ANSWER_EMPTY app_id=%s — model returned no answer text",
                    app_id,
                )

            self._save_to_history(app_id, user_message, completed)
            log.info(
                "<- chat_stream OK app_id=%s thinking_chars=%d answer_chars=%d "
                "yielded_thinking=%d yielded_answer=%d elapsed_ms=%.0f",
                app_id,
                thinking_chars,
                len(completed),
                thinking_yield_chars,
                answer_yield_chars,
                (time.perf_counter() - started) * 1000,
            )
        except Exception:
            log.exception(
                "<- chat_stream FAILED app_id=%s elapsed_ms=%.0f",
                app_id,
                (time.perf_counter() - started) * 1000,
            )
            raise

    def clear_session(self, app_id: str) -> None:
        with _cache_lock:
            removed = _session_cache.pop(app_id, None) is not None
        if removed:
            _logger().info("session cleared app_id=%s", app_id)

    # ---- 测试用例生成：三路并行 ----

    def _stream_one_prompt(
        self,
        system_prompt: str,
        user_template: str,
        q: queue.Queue,
        label: str,
    ):
        """在子线程中流式调用 LLM，把 token 推入共享队列"""
        log = _logger()
        started = time.perf_counter()
        stream_chars = 0
        log.info("-> stream_prompt label=%s user=%s", label, _preview(user_template))
        try:
            llm = self._create_llm(streaming=True)
            messages: list[BaseMessage] = [
                SystemMessage(content=system_prompt),
                HumanMessage(content=user_template),
            ]
            for token in _iter_llm_stream(phase=f"prompt:{label}", app_id=label, llm=llm, messages=messages):
                stream_chars += len(token)
                for ch in token:
                    q.put((label, ch))
            log.info(
                "<- stream_prompt OK label=%s chars=%d elapsed_ms=%.0f",
                label,
                stream_chars,
                (time.perf_counter() - started) * 1000,
            )
        except Exception as e:
            log.exception("<- stream_prompt FAILED label=%s elapsed_ms=%.0f", label, (time.perf_counter() - started) * 1000)
            q.put(("error", f"[{label}] {str(e)}"))
        finally:
            q.put((f"__finished__:{label}", ""))

    def _complete_one_prompt(
        self,
        system_prompt: str,
        user_template: str,
        q: queue.Queue,
        label: str,
        *,
        retries: int = SCENARIO_LLM_RETRIES,
    ):
        """非流式单次调用，完成后一次性写入队列（用于批量汇总展示）。"""
        log = _logger()
        last_err: Exception | None = None
        attempts = max(1, int(retries))
        log.info("-> complete_prompt label=%s attempts=%d user=%s", label, attempts, _preview(user_template))
        started = time.perf_counter()
        for attempt in range(attempts):
            try:
                llm = self._create_llm(streaming=False)
                messages: list[BaseMessage] = [
                    SystemMessage(content=system_prompt),
                    HumanMessage(content=user_template),
                ]
                resp = llm.invoke(messages)
                content = _normalize_invoke_content(resp.content)
                q.put((label, content))
                log.info(
                    "<- complete_prompt OK label=%s chars=%d attempt=%d elapsed_ms=%.0f",
                    label,
                    len(content),
                    attempt + 1,
                    (time.perf_counter() - started) * 1000,
                )
                return
            except Exception as e:
                last_err = e
                log.warning(
                    "complete_prompt retry label=%s attempt=%d/%d err=%s",
                    label,
                    attempt + 1,
                    attempts,
                    e,
                )
                if attempt < attempts - 1 and _is_retryable_llm_error(e):
                    time.sleep(2.0 * (attempt + 1))
                    continue
                break
        log.error("<- complete_prompt FAILED label=%s elapsed_ms=%.0f err=%s", label, (time.perf_counter() - started) * 1000, last_err)
        q.put(("error", f"[{label}] {last_err}"))

    def _complete_scenario_build(
        self,
        system_prompt: str,
        user_template: str,
        q: queue.Queue,
        label: str,
        *,
        boundary_tag: dict,
        test_case: dict,
        role_count: int = 3,
        deck_config: dict | None = None,
        llm_retries: int = SCENARIO_LLM_RETRIES,
        validation_retries: int = SCENARIO_BUILD_VALIDATION_RETRIES,
    ) -> None:
        """非流式构造场景：LLM 生成 → 解析校验 → 失败则带错误信息重试。"""
        log = _logger()
        user_msg = user_template
        last_err: Exception | None = None
        max_attempts = max(1, int(validation_retries))
        log.info(
            "-> complete_scenario label=%s validation_attempts=%d user=%s",
            label,
            max_attempts,
            _preview(user_template),
        )
        started = time.perf_counter()
        for attempt in range(max_attempts):
            raw_content: str | None = None
            network_attempts = max(1, int(llm_retries))
            for net_try in range(network_attempts):
                try:
                    llm = self._create_llm(streaming=False)
                    messages: list[BaseMessage] = [
                        SystemMessage(content=system_prompt),
                        HumanMessage(content=user_msg),
                    ]
                    resp = llm.invoke(messages)
                    raw_content = _normalize_invoke_content(resp.content)
                    break
                except Exception as e:
                    last_err = e
                    log.warning(
                        "complete_scenario network retry label=%s net=%d/%d err=%s",
                        label,
                        net_try + 1,
                        network_attempts,
                        e,
                    )
                    if net_try < network_attempts - 1 and _is_retryable_llm_error(e):
                        time.sleep(2.0 * (net_try + 1))
                        continue
                    q.put(("error", f"[{label}] {e}"))
                    return

            if not raw_content:
                q.put(("error", f"[{label}] LLM 无输出"))
                return

            try:
                normalized = parse_scenario_build_output(
                    raw_content,
                    boundary_tag=boundary_tag,
                    test_case=test_case,
                    role_count=role_count,
                    deck_config=deck_config,
                )
                q.put((label, json.dumps(normalized, ensure_ascii=False)))
                log.info(
                    "<- complete_scenario OK label=%s chars=%d validation_attempt=%d elapsed_ms=%.0f",
                    label,
                    len(raw_content),
                    attempt + 1,
                    (time.perf_counter() - started) * 1000,
                )
                return
            except Exception as e:
                last_err = e
                log.warning(
                    "complete_scenario validation retry label=%s attempt=%d/%d err=%s",
                    label,
                    attempt + 1,
                    max_attempts,
                    e,
                )
                if attempt < max_attempts - 1:
                    user_msg = (
                        f"{user_template}\n\n"
                        f"【上次生成未通过服务端校验，请修正后仅重新输出 JSON】\n"
                        f"{e}"
                    )
                    continue

        log.error(
            "<- complete_scenario FAILED label=%s elapsed_ms=%.0f err=%s",
            label,
            (time.perf_counter() - started) * 1000,
            last_err,
        )
        q.put(("error", f"[{label}] {last_err}"))

    def generate_test_cases_parallel(
        self, app_id: str, rules_text: str = "", user_hint: str = ""
    ) -> Generator[tuple[str, str], None, None]:
        """
        三路并行生成：
        - active:  主动出牌测试
        - follow:  跟牌对抗测试
        - special: 特殊牌型测试
        用户可以通过 user_hint 指定额外的补充条件。
        结果通过共享队列合并，label 为 active/follow/special/done/error
        """
        _logger().info(
            "-> generate_test_cases_parallel app_id=%s rules_chars=%d hint=%s",
            app_id,
            len(rules_text or ""),
            _preview(user_hint or ""),
        )
        started = time.perf_counter()
        act_system = build_active_prompt(rules_text, user_hint)
        fol_system = build_follow_prompt(rules_text, user_hint)
        spc_system = build_special_prompt(rules_text, user_hint)

        q: queue.Queue = queue.Queue()

        tasks = [
            (act_system, ACTIVE_USER_TEMPLATE, "active"),
            (fol_system, FOLLOW_USER_TEMPLATE, "follow"),
            (spc_system, SPECIAL_USER_TEMPLATE, "special"),
        ]

        with ThreadPoolExecutor(max_workers=3) as executor:
            for sys_prompt, user_tpl, label in tasks:
                executor.submit(self._stream_one_prompt, sys_prompt, user_tpl, q, label)

            finished_labels: set[str] = set()
            while len(finished_labels) < 3:
                try:
                    label, token = q.get(timeout=0.1)
                except queue.Empty:
                    continue
                if label.startswith("__finished__:"):
                    finished_labels.add(label.split(":", 1)[1])
                    continue
                yield (label, token)

            while True:
                try:
                    label, token = q.get_nowait()
                except queue.Empty:
                    break
                if label.startswith("__finished__:"):
                    continue
                yield (label, token)

        _logger().info(
            "<- generate_test_cases_parallel OK app_id=%s elapsed_ms=%.0f",
            app_id,
            (time.perf_counter() - started) * 1000,
        )
        yield ("done", "")

    def _invoke_sync(self, system_prompt: str, user_template: str) -> str:
        with _llm_trace("invoke_sync", user=_preview(user_template)):
            llm = self._create_llm(streaming=False)
            messages: list[BaseMessage] = [
                SystemMessage(content=system_prompt),
                HumanMessage(content=user_template),
            ]
            resp = llm.invoke(messages)
            content = _normalize_invoke_content(resp.content)
            _logger().info("invoke_sync response_chars=%d", len(content))
            return content

    def _dump_match_setup_config(self, match_setup_config: dict | None) -> dict | None:
        cfg = normalize_match_setup_config(match_setup_config)
        return cfg.model_dump() if cfg else None

    def generate_match_setup(
        self,
        rules_text: str,
        match_setup_config: dict,
        user_hint: str = "",
    ) -> str:
        """
        根据主角/配角两套操作模版，生成对局前置初始化 JSON（setup_mode=match_init）。
        match_setup_config 结构见 app.schemas.match_setup.MatchSetupConfig。
        """
        cfg = self._dump_match_setup_config(match_setup_config)
        if not cfg:
            raise ValueError("match_setup_config 不能为空")
        sys_p, usr_p = build_match_setup_messages(rules_text, cfg, user_hint)
        return self._invoke_sync(sys_p, usr_p)

    def _deck_prompt_kwargs(self, app_deck_context: dict | None) -> dict:
        ctx = app_deck_context or {}
        return {
            "deck_config": ctx.get("deck_config") or ctx,
            "role_count": int(ctx.get("role_count") or 3),
        }

    def _plan_boundary_tags(
        self,
        rules_text: str,
        test_case: dict,
        card_type_examples: str = "",
        user_hint: str = "",
        app_deck_context: dict | None = None,
    ) -> list[dict]:
        """阶段一（串联）：Planner 拆解边界标签列表。"""
        dk = self._deck_prompt_kwargs(app_deck_context)
        sys_p, usr_p = build_scenario_planner_messages(
            rules_text, test_case, card_type_examples, user_hint, **dk
        )
        raw = self._invoke_sync(sys_p, usr_p)
        try:
            parsed = parse_scenario_planner_output(raw)
            tags = parsed.get("boundary_tags") or []
            if tags:
                return tags
        except Exception:
            pass
        return fallback_boundary_tags(test_case)

    def generate_test_scenario_stream(
        self,
        rules_text: str,
        test_case: dict,
        card_type_examples: str = "",
        user_hint: str = "",
        match_setup_config: dict | None = None,
        app_deck_context: dict | None = None,
    ) -> Generator[tuple[str, str], None, None]:
        """单用例：Planner 串联 + 首条边界场景流式（兼容旧接口）。"""
        setup_cfg = self._dump_match_setup_config(match_setup_config)
        dk = self._deck_prompt_kwargs(app_deck_context)
        if setup_cfg:
            try:
                setup_raw = self.generate_match_setup(rules_text, setup_cfg, user_hint)
                yield ("match_setup", setup_raw)
            except Exception as exc:
                yield ("error", f"[match_setup] {exc}")

        tags = self._plan_boundary_tags(
            rules_text, test_case, card_type_examples, user_hint, app_deck_context
        )
        yield ("planner", json.dumps({"tags": tags}, ensure_ascii=False))
        if not tags:
            yield ("error", "Planner 未产出边界标签")
            yield ("done", "0")
            return
        first = tags[0]
        sys_p, usr_p = build_scenario_build_messages(
            rules_text, test_case, first, card_type_examples, user_hint, setup_cfg, **dk
        )
        q: queue.Queue = queue.Queue()
        with ThreadPoolExecutor(max_workers=1) as executor:
            fut = executor.submit(self._stream_one_prompt, sys_p, usr_p, q, "scenario")
            while not fut.done():
                try:
                    label, token = q.get(timeout=0.1)
                    yield (label, token)
                except queue.Empty:
                    pass
            while True:
                try:
                    label, token = q.get_nowait()
                    yield (label, token)
                except queue.Empty:
                    break
        yield ("done", "1")

    def generate_test_scenarios_parallel(
        self,
        rules_text: str,
        test_case: dict,
        card_type_examples: str = "",
        user_hint: str = "",
        match_setup_config: dict | None = None,
        app_deck_context: dict | None = None,
    ) -> Generator[tuple[str, str], None, None]:
        """单用例：Planner 串联 + 各边界标签场景并发生成。label: tag_id / planner / done / error"""
        setup_cfg = self._dump_match_setup_config(match_setup_config)
        dk = self._deck_prompt_kwargs(app_deck_context)
        if setup_cfg:
            try:
                setup_raw = self.generate_match_setup(rules_text, setup_cfg, user_hint)
                yield ("match_setup", setup_raw)
            except Exception as exc:
                yield ("error", f"[match_setup] {exc}")

        tags = self._plan_boundary_tags(
            rules_text, test_case, card_type_examples, user_hint, app_deck_context
        )
        yield ("planner", json.dumps({"tags": tags}, ensure_ascii=False))
        if not tags:
            yield ("error", "Planner 未产出边界标签")
            yield ("done", "0")
            return

        q: queue.Queue = queue.Queue()
        role_count = int(dk.get("role_count") or 3)
        tasks: list[dict] = []
        for tag in tags:
            tag_id = str(tag.get("tag_id") or tag.get("label") or "tag")
            sys_p, usr_p = build_scenario_build_messages(
                rules_text, test_case, tag, card_type_examples, user_hint, setup_cfg, **dk
            )
            tasks.append({
                "sys_p": sys_p,
                "usr_p": usr_p,
                "label": tag_id,
                "boundary_tag": tag,
                "test_case": test_case,
                "role_count": role_count,
                "deck_config": dk.get("deck_config"),
            })

        with ThreadPoolExecutor(max_workers=min(len(tasks), 12)) as executor:
            futures = [
                executor.submit(
                    self._complete_scenario_build,
                    t["sys_p"],
                    t["usr_p"],
                    q,
                    t["label"],
                    boundary_tag=t["boundary_tag"],
                    test_case=t["test_case"],
                    role_count=t["role_count"],
                    deck_config=t.get("deck_config"),
                )
                for t in tasks
            ]
            finished = 0
            while finished < len(tasks):
                try:
                    label, value = q.get(timeout=0.2)
                    if label == "error":
                        yield (label, value)
                    else:
                        yield (label, value)
                except queue.Empty:
                    pass
                finished = sum(1 for f in futures if f.done())

            while True:
                try:
                    label, value = q.get_nowait()
                    yield (label, value)
                except queue.Empty:
                    break

        yield ("done", str(len(tasks)))

    def generate_test_scenarios_batch_parallel(
        self,
        rules_text: str,
        test_cases: list[dict],
        user_hint: str = "",
        match_setup_config: dict | None = None,
        app_deck_context: dict | None = None,
    ) -> Generator[tuple[str, str], None, None]:
        """
        多测试用例场景生成：
        - 阶段一：每条用例 **串联** 调用 Planner 拆解 boundary_tags
        - 阶段二：所有 (用例 × 边界标签) **并行** 构造场景 JSON
        label: planner:{case_id} | meta_total | {case_id}:{tag_id} | progress | done | error
        """
        setup_cfg = self._dump_match_setup_config(match_setup_config)
        dk = self._deck_prompt_kwargs(app_deck_context)
        if setup_cfg:
            try:
                setup_raw = self.generate_match_setup(rules_text, setup_cfg, user_hint)
                yield ("match_setup", setup_raw)
            except Exception as exc:
                yield ("error", f"[match_setup] {exc}")

        build_tasks: list[dict] = []
        role_count = int(dk.get("role_count") or 3)

        for tc in test_cases:
            cid = str(tc.get("id") or "")
            if not cid:
                continue
            examples = str(tc.get("card_type_examples") or "")
            tc_payload = {
                "title": tc.get("title", ""),
                "prompt": tc.get("prompt", ""),
                "expected": tc.get("expected", ""),
                "tags": tc.get("tags") or [],
            }
            try:
                tags = self._plan_boundary_tags(
                    rules_text, tc_payload, examples, user_hint, app_deck_context
                )
            except Exception as exc:
                tags = fallback_boundary_tags(tc_payload)
                yield ("error", f"[planner:{cid}] {exc}")

            yield (
                "planner",
                json.dumps({"test_case_id": cid, "tags": tags}, ensure_ascii=False),
            )

            for tag in tags:
                tag_id = str(tag.get("tag_id") or tag.get("label") or "tag")
                sys_p, usr_p = build_scenario_build_messages(
                    rules_text, tc_payload, tag, examples, user_hint, setup_cfg, **dk
                )
                build_tasks.append({
                    "sys_p": sys_p,
                    "usr_p": usr_p,
                    "label": f"{cid}:{tag_id}",
                    "boundary_tag": tag,
                    "test_case": tc_payload,
                    "role_count": role_count,
                    "deck_config": dk.get("deck_config"),
                })

        total = len(build_tasks)
        yield ("meta_total", str(total))
        if total == 0:
            yield ("error", "没有可执行的生成任务")
            return

        q: queue.Queue = queue.Queue()
        max_workers = min(total, SCENARIO_BUILD_MAX_WORKERS)
        with ThreadPoolExecutor(max_workers=max_workers) as executor:
            futures = [
                executor.submit(
                    self._complete_scenario_build,
                    t["sys_p"],
                    t["usr_p"],
                    q,
                    t["label"],
                    boundary_tag=t["boundary_tag"],
                    test_case=t["test_case"],
                    role_count=t["role_count"],
                    deck_config=t.get("deck_config"),
                )
                for t in build_tasks
            ]
            received = 0
            while received < total:
                try:
                    label, value = q.get(timeout=1.0)
                except queue.Empty:
                    if all(f.done() for f in futures):
                        break
                    continue
                received += 1
                if label == "error":
                    yield (label, value)
                else:
                    yield ("progress", f"{received}/{total}")
                    yield (label, value)

            while True:
                try:
                    label, value = q.get_nowait()
                except queue.Empty:
                    break
                received += 1
                if label == "error":
                    yield (label, value)
                else:
                    yield ("progress", f"{received}/{total}")
                    yield (label, value)

        yield ("done", str(total))


def clear_all_sessions() -> None:
    with _cache_lock:
        count = len(_session_cache)
        _session_cache.clear()
    if count:
        _logger().info("clear_all_sessions removed=%d", count)