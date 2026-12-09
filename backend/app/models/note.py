from __future__ import annotations

from enum import StrEnum

from sqlalchemy import JSON, Boolean, ForeignKey, Integer, String, Text
from sqlalchemy import Enum as SAEnum
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base


class Author(StrEnum):
    LLM = "llm"
    USER = "user"


class NoteSection(Base):
    __tablename__ = "note_sections"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    session_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("sessions.id", ondelete="CASCADE"), nullable=False
    )
    title: Mapped[str] = mapped_column(String(255), nullable=False)
    order: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    author: Mapped[Author] = mapped_column(
        SAEnum(Author, name="note_author"), nullable=False
    )
    # Titles the user renamed the section away from, oldest first: an LLM
    # add_section with one of them maps back to this section.
    previous_titles: Mapped[list[str]] = mapped_column(
        JSON, default=list, nullable=False
    )


class NoteBlock(Base):
    __tablename__ = "note_blocks"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    session_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("sessions.id", ondelete="CASCADE"), nullable=False
    )
    section_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("note_sections.id", ondelete="CASCADE"), nullable=False
    )
    text: Mapped[str] = mapped_column(Text, nullable=False)
    order: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    author: Mapped[Author] = mapped_column(
        SAEnum(Author, name="note_author"), nullable=False
    )
    # Tombstone: a block the user deleted, or the old text of a block the user
    # edited. Kept (hidden) so the LLM cannot resurrect that text.
    deleted: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
