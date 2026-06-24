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
import threading
import queue
import time
from concurrent.futures import ThreadPoolExecutor
from typing import Optional, Generator, Literal

from langchain_community.chat_models import ChatTongyi
from langchain_community.embeddings import DashScopeEmbeddings
from langchain_community.vectorstores import FAISS
from langchain_core.messages import HumanMessage, SystemMessage, AIMessage, BaseMessage
from langchain_openai import ChatOpenAI

from app.core.config import settings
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


def _is_retryable_llm_error(exc: Exception) -> bool:
    msg = str(exc).lower()
    return (
        "timeout" in msg
        or "timed out" in msg
        or "429" in msg
        or "rate limit" in msg
        or "too many" in msg
    )


def normalize_openai_base_url(base_url: str) -> str:
    """规范化 OpenAI 兼容 Base URL（修正 DashScope 常见误填）。"""
    url = (base_url or settings.llm_base_url or "").strip().rstrip("/")
    if not url:
        return settings.llm_base_url.rstrip("/")
    if "dashscope.aliyuncs.com" in url and url.endswith("/api/v1"):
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

    def _create_llm(self, streaming: bool = False):
        if not self.config.is_valid:
            raise ValueError("缺少 API Key，请在「模型配置」中设置默认模型并填写 API Key")

        base_url = normalize_openai_base_url(self.config.base_url)
        timeout = self.config.request_timeout or settings.llm_request_timeout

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
        embeddings = self._create_embeddings()
        return FAISS.from_texts(self.document_texts, embeddings)

    def _get_or_create_session(self, app_id: str) -> dict:
        with _cache_lock:
            if app_id in _session_cache:
                return _session_cache[app_id]
            vector_store = self._build_vector_store()
            session = {"history": [], "vector_store": vector_store}
            _session_cache[app_id] = session
            return session

    def _build_messages(self, app_id: str, user_message: str) -> list[BaseMessage]:
        session = self._get_or_create_session(app_id)
        history: list[BaseMessage] = session["history"]
        vector_store: Optional[FAISS] = session.get("vector_store")
        context = ""
        if vector_store:
            docs = vector_store.similarity_search(user_message, k=RETRIEVAL_K)
            context = "\n\n".join([d.page_content for d in docs])
        system_prompt = build_system_prompt(context)
        messages: list[BaseMessage] = [SystemMessage(content=system_prompt)]
        recent = history[-MAX_HISTORY:] if len(history) > MAX_HISTORY else history
        messages.extend(recent)
        messages.append(HumanMessage(content=user_message))
        return messages

    def _save_to_history(self, app_id: str, user_message: str, ai_content: str):
        session = self._get_or_create_session(app_id)
        session["history"].append(HumanMessage(content=user_message))
        session["history"].append(AIMessage(content=ai_content))

    def chat(self, app_id: str, user_message: str) -> str:
        answer_tokens: list[str] = []
        for phase, token in self.chat_stream_with_thinking(app_id, user_message):
            if phase == "answer":
                answer_tokens.append(token)
        return "".join(answer_tokens)

    async def achat(self, app_id: str, user_message: str) -> str:
        loop = asyncio.get_running_loop()
        return await loop.run_in_executor(None, self.chat, app_id, user_message)

    def chat_stream_with_thinking(
        self, app_id: str, user_message: str
    ) -> Generator[tuple[Literal["thinking", "answer"], str], None, None]:
        llm = self._create_llm(streaming=True)
        thinking_system, thinking_user = build_thinking_messages(user_message)
        for chunk in llm.stream([SystemMessage(content=thinking_system), HumanMessage(content=thinking_user)]):
            token = chunk.content
            if isinstance(token, str) and token:
                for ch in token:
                    yield ("thinking", ch)
        messages = self._build_messages(app_id, user_message)
        raw_tokens: list[str] = []
        for chunk in llm.stream(messages):
            token = chunk.content
            if isinstance(token, str) and token:
                raw_tokens.append(token)
                for ch in token:
                    yield ("answer", ch)
        completed = "".join(raw_tokens)
        self._save_to_history(app_id, user_message, completed)

    def clear_session(self, app_id: str) -> None:
        with _cache_lock:
            _session_cache.pop(app_id, None)

    # ---- 测试用例生成：三路并行 ----

    def _stream_one_prompt(
        self,
        system_prompt: str,
        user_template: str,
        q: queue.Queue,
        label: str,
    ):
        """在子线程中流式调用 LLM，把 token 推入共享队列"""
        try:
            llm = self._create_llm(streaming=True)
            messages: list[BaseMessage] = [
                SystemMessage(content=system_prompt),
                HumanMessage(content=user_template),
            ]
            for chunk in llm.stream(messages):
                token = chunk.content
                if isinstance(token, str) and token:
                    for ch in token:
                        q.put((label, ch))
        except Exception as e:
            q.put(("error", f"[{label}] {str(e)}"))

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
        last_err: Exception | None = None
        attempts = max(1, int(retries))
        for attempt in range(attempts):
            try:
                llm = self._create_llm(streaming=False)
                messages: list[BaseMessage] = [
                    SystemMessage(content=system_prompt),
                    HumanMessage(content=user_template),
                ]
                resp = llm.invoke(messages)
                content = resp.content if isinstance(resp.content, str) else str(resp.content or "")
                q.put((label, content))
                return
            except Exception as e:
                last_err = e
                if attempt < attempts - 1 and _is_retryable_llm_error(e):
                    time.sleep(2.0 * (attempt + 1))
                    continue
                break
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
            futures = []
            for sys_prompt, user_tpl, label in tasks:
                f = executor.submit(self._stream_one_prompt, sys_prompt, user_tpl, q, label)
                futures.append(f)

            finished = 0
            while finished < 3:
                try:
                    label, token = q.get(timeout=0.1)
                    yield (label, token)
                except queue.Empty:
                    pass
                finished = sum(1 for f in futures if f.done())

            while True:
                try:
                    label, token = q.get_nowait()
                    yield (label, token)
                except queue.Empty:
                    break

        yield ("done", "")

    def _invoke_sync(self, system_prompt: str, user_template: str) -> str:
        llm = self._create_llm(streaming=False)
        messages: list[BaseMessage] = [
            SystemMessage(content=system_prompt),
            HumanMessage(content=user_template),
        ]
        resp = llm.invoke(messages)
        return resp.content if isinstance(resp.content, str) else str(resp.content or "")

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
        tasks = []
        for tag in tags:
            tag_id = str(tag.get("tag_id") or tag.get("label") or "tag")
            sys_p, usr_p = build_scenario_build_messages(
                rules_text, test_case, tag, card_type_examples, user_hint, setup_cfg, **dk
            )
            tasks.append((sys_p, usr_p, tag_id))

        with ThreadPoolExecutor(max_workers=min(len(tasks), 12)) as executor:
            futures = [
                executor.submit(self._complete_one_prompt, sys_p, usr_p, q, label)
                for sys_p, usr_p, label in tasks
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

        build_tasks: list[tuple[str, str, str]] = []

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
                build_tasks.append((sys_p, usr_p, f"{cid}:{tag_id}"))

        total = len(build_tasks)
        yield ("meta_total", str(total))
        if total == 0:
            yield ("error", "没有可执行的生成任务")
            return

        q: queue.Queue = queue.Queue()
        max_workers = min(total, SCENARIO_BUILD_MAX_WORKERS)
        with ThreadPoolExecutor(max_workers=max_workers) as executor:
            futures = [
                executor.submit(self._complete_one_prompt, sys_p, usr_p, q, label)
                for sys_p, usr_p, label in build_tasks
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
        _session_cache.clear()