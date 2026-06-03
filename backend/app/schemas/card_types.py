from typing import List, Optional

from pydantic import BaseModel, Field


class CardTypeSummary(BaseModel):
    type: str
    name: str
    count: int = 0


class CardTypeItem(BaseModel):
    id: int
    cards: str
    type: str
    minor_size: int = 0
    major_shape: str = ""
    type_value: str = ""


class CardTypeListResponse(BaseModel):
    type: str
    name: str
    total: int
    page: int
    page_size: int
    minor_size: Optional[int] = None
    minor_sizes: List[int] = Field(default_factory=list)
    items: List[CardTypeItem]
