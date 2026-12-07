from datetime import datetime

from pydantic import BaseModel, ConfigDict

from app.schemas.checklist import ChecklistItemIn, ChecklistItemOut


class SessionCreate(BaseModel):
    title: str
    items: list[ChecklistItemIn]


class SessionOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    title: str
    created_at: datetime
    ended_at: datetime | None
    transcript: str
    items: list[ChecklistItemOut]
