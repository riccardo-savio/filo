from pydantic import BaseModel, ConfigDict

from app.models.note import Author


class NoteBlockOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    text: str
    author: Author
    order: int


class NoteSectionOut(BaseModel):
    id: str
    title: str
    author: Author
    order: int
    blocks: list[NoteBlockOut]


class SectionIn(BaseModel):
    title: str


class BlockIn(BaseModel):
    section_id: str
    text: str


class BlockPatch(BaseModel):
    text: str | None = None
    section_id: str | None = None
    # 0-based position in the target section.
    index: int | None = None
