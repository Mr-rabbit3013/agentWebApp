"""从 all_card_types.txt 加载斗地主牌型组合，支持按类型分页查询。"""

from __future__ import annotations

import json
import os
import threading
from collections import defaultdict
from typing import Any, Dict, List, Optional, Tuple

from app.core.config import settings

CARD_TYPE_META: List[Dict[str, str]] = [
    {"type": "single", "name": "单张"},
    {"type": "couple", "name": "一对"},
    {"type": "triple", "name": "三张"},
    {"type": "bomb", "name": "炸弹"},
    {"type": "rocket", "name": "火箭"},
    {"type": "single_series", "name": "单顺"},
    {"type": "couple_series", "name": "双顺"},
    {"type": "triple_series", "name": "飞机"},
    {"type": "four", "name": "四张(非炸弹)"},
]


class CardTypeService:
    _cache: Optional[Dict[str, List[Dict[str, Any]]]] = None
    _lock = threading.Lock()

    @property
    def data_path(self) -> str:
        return os.path.join(settings.card_types_data_path, "all_card_types.txt")

    def _ensure_loaded(self) -> None:
        if self._cache is not None:
            return
        with self._lock:
            if self._cache is not None:
                return
            cache: Dict[str, List[Dict[str, Any]]] = defaultdict(list)
            path = self.data_path
            if not os.path.isfile(path):
                self._cache = {}
                return
            with open(path, "r", encoding="utf-8") as f:
                for line in f:
                    line = line.strip()
                    if not line:
                        continue
                    obj = json.loads(line)
                    cache[obj["type"]].append(obj)
            self._cache = dict(cache)

    def list_summary(self) -> List[Dict[str, Any]]:
        self._ensure_loaded()
        result = []
        for meta in CARD_TYPE_META:
            t = meta["type"]
            items = (self._cache or {}).get(t, [])
            result.append(
                {
                    "type": t,
                    "name": meta["name"],
                    "count": len(items),
                }
            )
        return result

    def get_type_meta(self, card_type: str) -> Optional[Dict[str, str]]:
        for meta in CARD_TYPE_META:
            if meta["type"] == card_type:
                return meta
        return None

    def sample_by_type(
        self,
        card_type: str,
        minor_size: Optional[int] = None,
        limit: int = 10,
    ) -> List[Dict[str, Any]]:
        """返回某牌型的样例组合，供场景生成提示词引用。"""
        self._ensure_loaded()
        items = list((self._cache or {}).get(card_type, []))
        if minor_size is not None:
            items = [x for x in items if int(x.get("minor_size", 0)) == minor_size]
        return items[:limit]

    def format_samples_text(
        self,
        card_type: str,
        minor_size: Optional[int] = None,
        limit: int = 8,
    ) -> str:
        samples = self.sample_by_type(card_type, minor_size=minor_size, limit=limit)
        if not samples:
            return ""
        lines = []
        for s in samples:
            lines.append(
                f"- id={s.get('id')} minor_size={s.get('minor_size')} cards={s.get('cards')}"
            )
        return "\n".join(lines)

    def list_minor_sizes(self, card_type: str) -> List[int]:
        self._ensure_loaded()
        items = (self._cache or {}).get(card_type, [])
        return sorted({int(x["minor_size"]) for x in items})

    def list_items(
        self,
        card_type: str,
        page: int = 1,
        page_size: int = 50,
        minor_size: Optional[int] = None,
    ) -> Tuple[List[Dict[str, Any]], int]:
        self._ensure_loaded()
        items = list((self._cache or {}).get(card_type, []))
        if minor_size is not None:
            items = [x for x in items if int(x.get("minor_size", 0)) == minor_size]
        total = len(items)
        page = max(1, page)
        page_size = min(max(1, page_size), 200)
        start = (page - 1) * page_size
        end = start + page_size
        page_items = items[start:end]
        return [_normalize_item(x) for x in page_items], total

    def list_items_by_type(
        self,
        card_type: str,
        minor_size: int | None = None,
    ) -> List[Dict[str, Any]]:
        self._ensure_loaded()
        items = list((self._cache or {}).get(card_type, []))
        if minor_size is not None:
            items = [x for x in items if int(x.get("minor_size", 0)) == minor_size]
        return items

    def match_library_items_for_throw(
        self,
        card_type: str,
        minor_size: Optional[int],
        cards: List[str],
    ) -> List[Dict[str, Any]]:
        """将实际打出的 Card_* 与牌库组合按 rank multiset 匹配。"""
        if not card_type or not cards:
            return []
        from app.business.card_rank_match import card_enums_to_rank_tokens, library_cards_str_to_rank_tokens

        self._ensure_loaded()
        throw_ranks = card_enums_to_rank_tokens(cards)
        if not throw_ranks:
            return []
        items = self.list_items_by_type(card_type, minor_size=minor_size)
        matches: List[Dict[str, Any]] = []
        for item in items:
            item_ranks = library_cards_str_to_rank_tokens(str(item.get("cards") or ""))
            if item_ranks != throw_ranks:
                continue
            matches.append(
                {
                    "type": card_type,
                    "item_id": int(item.get("id", 0)),
                    "cards": str(item.get("cards") or ""),
                }
            )
        return matches


def _normalize_item(obj: Dict[str, Any]) -> Dict[str, Any]:
    return {
        "id": obj.get("id"),
        "cards": obj.get("cards", ""),
        "type": obj.get("type", ""),
        "minor_size": int(obj.get("minor_size", 0)),
        "major_shape": obj.get("major_shape", ""),
        "type_value": str(obj.get("id", "")),
    }


card_type_service = CardTypeService()
