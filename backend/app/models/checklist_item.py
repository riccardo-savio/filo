from enum import Enum

from sqlalchemy import Float, ForeignKey, Integer, String, Text
from sqlalchemy import Enum as SAEnum
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.db import Base


class ItemState(str, Enum):
    OPEN = "open"
    CANDIDATE = "candidate"
    DISCUSSED = "discussed"


class ChecklistItem(Base):
    __tablename__ = "checklist_items"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    session_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("sessions.id", ondelete="CASCADE"), nullable=False
    )
    title: Mapped[str] = mapped_column(String(255), nullable=False)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    state: Mapped[ItemState] = mapped_column(
        SAEnum(ItemState, name="item_state"),
        default=ItemState.OPEN,
        nullable=False,
    )
    evidence: Mapped[str | None] = mapped_column(Text, nullable=True)
    confidence: Mapped[float | None] = mapped_column(Float, nullable=True)
    order: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    # cycles remaining before this item is eligible for classifier flagging
    # again after a reject. 0 = eligible.
    cooldown_cycles: Mapped[int] = mapped_column(Integer, default=0, nullable=False)

    session: Mapped["Session"] = relationship("Session", back_populates="items")  # noqa: F821
