from pydantic import BaseModel, ConfigDict

from app.models.checklist_item import ItemState


class ChecklistItemIn(BaseModel):
    title: str
    description: str | None = None


class ChecklistItemOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    title: str
    description: str | None = None
    state: ItemState
    evidence: str | None = None
    confidence: float | None = None
    order: int
