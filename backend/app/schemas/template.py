from pydantic import BaseModel, ConfigDict

from app.schemas.checklist import ChecklistItemIn


class TemplateCreate(BaseModel):
    name: str
    items: list[ChecklistItemIn]


class TemplateOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    name: str
    items: list[ChecklistItemIn]
