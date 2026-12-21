import uuid
from datetime import datetime, timezone
from sqlalchemy import Column, String, Float, Boolean, DateTime, ForeignKey, Integer
from .database import Base


def _uuid():
    return str(uuid.uuid4())


class User(Base):
    __tablename__ = "users"

    id            = Column(String, primary_key=True, default=_uuid)
    email         = Column(String, unique=True, nullable=False, index=True)
    password_hash = Column(String, nullable=False)
    role          = Column(String, nullable=False)
    first_name    = Column(String, nullable=True)
    last_name     = Column(String, nullable=True)
    id_number     = Column(String, nullable=True)   # HMAC of the ID, never the raw number
    id_last3      = Column(String, nullable=True)
    fcm_token     = Column(String, nullable=True)
    created_at    = Column(DateTime, default=lambda: datetime.now(timezone.utc))


class Family(Base):
    __tablename__ = "families"

    id          = Column(String, primary_key=True, default=_uuid)
    guardian_id = Column(String, ForeignKey("users.id"), nullable=False)
    invite_code = Column(String, unique=True, nullable=False, index=True)
    created_at  = Column(DateTime, default=lambda: datetime.now(timezone.utc))


class RegisteredChild(Base):
    """Guardian pre-registers a child's identity before they join."""
    __tablename__ = "registered_children"

    id              = Column(String, primary_key=True, default=_uuid)
    family_id       = Column(String, ForeignKey("families.id"), nullable=False)
    first_name      = Column(String, nullable=False)
    last_name       = Column(String, nullable=False)
    id_number       = Column(String, nullable=False)  # HMAC of the ID
    id_last3        = Column(String, nullable=True)
    linked_child_id = Column(String, ForeignKey("users.id"), nullable=True)


class FamilyMember(Base):
    __tablename__ = "family_members"

    id        = Column(String, primary_key=True, default=_uuid)
    family_id = Column(String, ForeignKey("families.id"), nullable=False)
    child_id  = Column(String, ForeignKey("users.id"), nullable=False)


class Alert(Base):
    __tablename__ = "alerts"

    id           = Column(String, primary_key=True, default=_uuid)
    family_id    = Column(String, ForeignKey("families.id"), nullable=False, index=True)
    child_id     = Column(String, ForeignKey("users.id"), nullable=False)
    message_text = Column(String, nullable=False)   # trimmed to 280 chars, deleted after retention
    source_app   = Column(String, nullable=True)
    sender       = Column(String, nullable=True)    # who sent it, as the notification showed it
    sender_key   = Column(String, nullable=True, index=True)  # normalised sender, for repeat counting
    prob_bully   = Column(Float, nullable=False)
    is_bullying  = Column(Boolean, nullable=False)
    categories   = Column(String, nullable=True)    # "insult,threat"
    severity     = Column(Integer, nullable=True)   # 1 low, 2 medium, 3 high
    repeated     = Column(Boolean, default=False)   # same sender flagged several times recently
    pushed       = Column(Boolean, default=False)   # guardian got a push for this one
    timestamp    = Column(DateTime, default=lambda: datetime.now(timezone.utc), index=True)
    is_read      = Column(Boolean, default=False)
