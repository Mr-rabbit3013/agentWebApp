"""
LangChain RAG + Memory 核心聊天服务
- 使用 ChatOpenAI 兼容模式连接 DashScope API（deepseek-v4-pro）
- 每个 app_id 维护独立的对话记忆（手工管理消息列表）
- 从文档管理模块加载文本构建 FAISS 向量库
- 手动 RAG：检索 → 拼接上下文 → LLM 生成
- 支持流式与非流式两种调用
"""

import asyncio
import threading
from typing import Optional, Generator, Literal

from langchain_community.chat_models import ChatTongyi
from langchain_community.embeddings import DashScopeEmbeddings
from langchain_community.vectorstores import FAISS
from langchain_core.messages import HumanMessage, SystemMessage, AIMessage, BaseMessage

from app.core.config import settings

# ---- 全局会话级缓存 ----
# key: app_id, value: { "history": list[BaseMessage], "vector_store" }
_session_cache: dict[str, dict] = {}
_cache_lock = threading.Lock()

RETRIEVAL_K = 4
MAX_HISTORY = 20


class LLMConfig:
    def __init__(
        self,
        api_key: str = "",
        model: str = "",
        base_url: str = "",
        temperature: float = 0.5,
        max_tokens: int = 4096,
    ):
        self.api_key = api_key or settings.dashscope_api_key
        self.model = model or settings.llm_model
        self.base_url = base_url or settings.llm_base_url
        self.temperature = temperature
        self.max_tokens = max_tokens

    @property
    def is_valid(self) -> bool:
        return bool(self.api_key)


class LLMService:
    def __init__(self, config: LLMConfig, document_texts: Optional[list[str]] = None):
        self.config = config
        self.document_texts = document_texts or []

    # ---- 模型 ----

    def _create_llm(self, streaming: bool = False):
        """创建 ChatTongyi 实例，直连 DashScope 原生 API"""
        if not self.config.is_valid:
            raise ValueError("缺少 DASHSCOPE_API_KEY")

        model_kwargs: dict = {}
        if self.config.max_tokens and self.config.max_tokens > 0:
            model_kwargs["max_tokens"] = self.config.max_tokens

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

    # ---- 向量库 ----

    def _build_vector_store(self) -> Optional[FAISS]:
        if not self.document_texts:
            return None
        embeddings = self._create_embeddings()
        return FAISS.from_texts(self.document_texts, embeddings)

    # ---- 会话 ----

    def _get_or_create_session(self, app_id: str) -> dict:
        with _cache_lock:
            if app_id in _session_cache:
                return _session_cache[app_id]
            vector_store = self._build_vector_store()
            session = {"history": [], "vector_store": vector_store}
            _session_cache[app_id] = session
            return session

    # ---- 构建消息 ----

    def _build_messages(self, app_id: str, user_message: str) -> list[BaseMessage]:
        session = self._get_or_create_session(app_id)
        history: list[BaseMessage] = session["history"]
        vector_store: Optional[FAISS] = session.get("vector_store")

        context = ""
        if vector_store:
            docs = vector_store.similarity_search(user_message, k=RETRIEVAL_K)
            context = "\n\n".join([d.page_content for d in docs])

        system_prompt = "你是畅唐游戏的智能测试助手，帮助用户完成游戏测试、规则验证等任务。请用中文回复。"
        if context:
            system_prompt += f"\n\n以下是与当前问题相关的参考文档内容：\n{context}"

        messages: list[BaseMessage] = [SystemMessage(content=system_prompt)]
        recent = history[-MAX_HISTORY:] if len(history) > MAX_HISTORY else history
        messages.extend(recent)
        messages.append(HumanMessage(content=user_message))
        return messages

    def _save_to_history(self, app_id: str, user_message: str, ai_content: str):
        session = self._get_or_create_session(app_id)
        session["history"].append(HumanMessage(content=user_message))
        session["history"].append(AIMessage(content=ai_content))

    # ---- 非流式 ----

    def chat(self, app_id: str, user_message: str) -> str:
        llm = self._create_llm(streaming=False)
        messages = self._build_messages(app_id, user_message)
        response = llm.invoke(messages)
        self._save_to_history(app_id, user_message, response.content)
        return response.content

    async def achat(self, app_id: str, user_message: str) -> str:
        loop = asyncio.get_running_loop()
        return await loop.run_in_executor(None, self.chat, app_id, user_message)

    # ---- 流式 ----

    def chat_stream(self, app_id: str, user_message: str) -> Generator[str, None, None]:
        """流式生成，逐字输出（打字机效果）"""
        llm = self._create_llm(streaming=True)
        messages = self._build_messages(app_id, user_message)
        raw_tokens: list[str] = []

        for chunk in llm.stream(messages):
            token = chunk.content
            if isinstance(token, str) and token:
                raw_tokens.append(token)
                for ch in token:
                    yield ch

        completed = "".join(raw_tokens)
        self._save_to_history(app_id, user_message, completed)

    def chat_stream_with_thinking(
        self, app_id: str, user_message: str
    ) -> Generator[tuple[Literal["thinking", "answer"], str], None, None]:
        """
        两阶段流式生成，逐字输出（打字机效果）：
        Phase 1: thinking — 推理过程
        Phase 2: answer   — 最终答案
        """
        llm = self._create_llm(streaming=True)

        # ---- Phase 1: Thinking ----
        thinking_prompt = (
            "用户问题：" + user_message + "\n\n"
            "请先深呼吸分析这个问题，展示你的推理过程、关键考虑因素和可能的方案。"
            "以「正在分析……」开头。"
        )
        thinking_messages: list[BaseMessage] = [
            SystemMessage(
                content=(
                    "你是畅唐游戏的智能测试助手。请用中文展示清晰的思考过程，"
                    "用分步结构：1.理解问题 2.分析要点 3.解决方案。保持简洁，100-200字。"
                )
            ),
            HumanMessage(content=thinking_prompt),
        ]

        for chunk in llm.stream(thinking_messages):
            token = chunk.content
            if isinstance(token, str) and token:
                for ch in token:
                    yield ("thinking", ch)

        # ---- Phase 2: Answer ----
        messages = self._build_messages(app_id, user_message)
        # 从 history 中取最后一个 user message 的内容作为提示
        raw_tokens: list[str] = []

        for chunk in llm.stream(messages):
            token = chunk.content
            if isinstance(token, str) and token:
                raw_tokens.append(token)
                for ch in token:
                    yield ("answer", ch)

        completed = "".join(raw_tokens)
        self._save_to_history(app_id, user_message, completed)

    # ---- 清理 ----

    def clear_session(self, app_id: str) -> None:
        with _cache_lock:
            _session_cache.pop(app_id, None)


def clear_all_sessions() -> None:
    with _cache_lock:
        _session_cache.clear()