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
    token_version = Column(Integer, default=0)   # bump = every access token of this user is revoked
    language      = Column(String(5), nullable=True)  # push language: "en" / "he" (None = en)


class Family(Base):
    __tablename__ = "families"

    id          = Column(String, primary_key=True, default=_uuid)
    guardian_id = Column(String, ForeignKey("users.id"), nullable=False)
    invite_code = Column(String, unique=True, nullable=False, index=True)
    created_at  = Column(DateTime, default=lambda: datetime.now(timezone.utc))
    settings    = Column(String, nullable=True)     # JSON, see api/policy.py
    last_digest_at          = Column(DateTime, nullable=True)
    guardian_invite_hash    = Column(String, nullable=True)   # sha256 of the co-guardian code
    guardian_invite_expires = Column(DateTime, nullable=True)
    last_catchup_at         = Column(DateTime, nullable=True)   # Round 3: quiet/school-hours catch-up push
    last_weekly_at          = Column(DateTime, nullable=True)   # night server5: weekly summary push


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
    pushed_at    = Column(DateTime, nullable=True)   # when that push went out (push cooldown)
    timestamp    = Column(DateTime, default=lambda: datetime.now(timezone.utc), index=True)
    is_read      = Column(Boolean, default=False)
    status       = Column(String, nullable=True)    # new / seen / resolved / false_positive
    status_changed_at = Column(DateTime, nullable=True)
    guardian_note     = Column(String, nullable=True)   # the guardian's own note, <= 200 chars
    scores            = Column(String, nullable=True)   # JSON {category: probability}; no text
    push_decision     = Column(String, nullable=True)   # now / cooldown / deferred / caught_up (Round 3)
    is_test           = Column(Boolean, default=False)  # "Test protection" button: not a real message


def real_alerts():
    """SQL condition: leave out test alerts (the child's "Test protection" button) from
    summaries, reports, repeat counting and retraining. Old rows have NULL = real."""
    from sqlalchemy import or_
    return or_(Alert.is_test.is_(None), Alert.is_test == False)  # noqa: E712


# ── v3: sessions, multi-guardian, audit, feedback, check-ins ─────────────────
# New tables are created by Base.metadata.create_all(); new columns on the old
# tables above are added by main._NEW_COLUMNS.

class RefreshToken(Base):
    """Long-lived, revocable session. Only the SHA-256 of the token is stored."""
    __tablename__ = "refresh_tokens"

    id           = Column(String, primary_key=True, default=_uuid)
    user_id      = Column(String, ForeignKey("users.id"), nullable=False, index=True)
    token_hash   = Column(String, nullable=False, unique=True, index=True)
    device       = Column(String, nullable=True)
    created_at   = Column(DateTime, default=lambda: datetime.now(timezone.utc))
    expires_at   = Column(DateTime, nullable=False)
    last_used_at = Column(DateTime, nullable=True)
    revoked_at   = Column(DateTime, nullable=True)
    rotated      = Column(Boolean, default=False)   # revoked because it was exchanged for a new one


class FamilyGuardian(Base):
    """Extra guardians of a family. The owner stays in Family.guardian_id."""
    __tablename__ = "family_guardians"

    id          = Column(String, primary_key=True, default=_uuid)
    family_id   = Column(String, ForeignKey("families.id"), nullable=False, index=True)
    guardian_id = Column(String, ForeignKey("users.id"), nullable=False, unique=True, index=True)
    added_at    = Column(DateTime, default=lambda: datetime.now(timezone.utc))


class AuditLog(Base):
    """What guardians did. Never holds message text."""
    __tablename__ = "audit_log"

    id         = Column(String, primary_key=True, default=_uuid)
    family_id  = Column(String, ForeignKey("families.id"), nullable=False, index=True)
    actor_id   = Column(String, nullable=True)
    action     = Column(String, nullable=False)
    target_id  = Column(String, nullable=True)
    detail     = Column(String, nullable=True)    # <= 200 chars, e.g. "status=resolved"
    created_at = Column(DateTime, default=lambda: datetime.now(timezone.utc), index=True)


class ModelFeedback(Base):
    """A guardian's verdict on an alert, for retraining. `text` only if the guardian opted in."""
    __tablename__ = "model_feedback"

    id           = Column(String, primary_key=True, default=_uuid)
    family_id    = Column(String, ForeignKey("families.id"), nullable=False, index=True)
    child_id     = Column(String, nullable=True, index=True)   # so deleting a child deletes this too
    alert_id     = Column(String, nullable=True, index=True)
    verdict      = Column(String, nullable=False)              # false_positive / confirmed
    categories   = Column(String, nullable=True)
    scores       = Column(String, nullable=True)
    severity     = Column(Integer, nullable=True)
    prob_bully   = Column(Float, nullable=True)
    source_app   = Column(String, nullable=True)
    model_source = Column(String, nullable=True)
    text         = Column(String, nullable=True)
    created_at   = Column(DateTime, default=lambda: datetime.now(timezone.utc), index=True)


class CheckIn(Base):
    """A guardian's gentle check-in to a child, or the child's own "I'm OK" / "I need help"."""
    __tablename__ = "checkins"

    id              = Column(String, primary_key=True, default=_uuid)
    family_id       = Column(String, ForeignKey("families.id"), nullable=False, index=True)
    child_id        = Column(String, ForeignKey("users.id"), nullable=False, index=True)
    initiator       = Column(String, nullable=False)    # guardian / child
    guardian_id     = Column(String, nullable=True)
    message         = Column(String, nullable=True)     # guardian's check-in text, <= 200
    response        = Column(String, nullable=True)     # ok / talk / help
    note            = Column(String, nullable=True)     # child's optional note, <= 140
    created_at      = Column(DateTime, default=lambda: datetime.now(timezone.utc), index=True)
    responded_at    = Column(DateTime, nullable=True)
    acknowledged_by = Column(String, nullable=True)
    acknowledged_at = Column(DateTime, nullable=True)


# ── Round 3: child device tokens + protection health ─────────────────────────

class DeviceToken(Base):
    """One child phone. Only the SHA-256 of the token is stored (see api/devices.py).
    token_hash is NULL for a status-only row (an older app that reports health with its
    normal access token). The heartbeat columns hold the phone's latest health report:
    booleans and counters only, never message data."""
    __tablename__ = "device_tokens"

    id           = Column(String, primary_key=True, default=_uuid)
    child_id     = Column(String, ForeignKey("users.id"), nullable=False, index=True)
    family_id    = Column(String, ForeignKey("families.id"), nullable=False, index=True)
    token_hash   = Column(String, nullable=True, unique=True, index=True)
    name         = Column(String, nullable=True)     # "Pixel 7", <= 60
    scopes       = Column(String, nullable=False, default="monitor,heartbeat,help,config")
    created_at   = Column(DateTime, default=lambda: datetime.now(timezone.utc))
    last_used_at = Column(DateTime, nullable=True)
    revoked_at   = Column(DateTime, nullable=True)
    revoked_by   = Column(String, nullable=True)     # guardian / child / system
    # latest heartbeat
    last_heartbeat_at   = Column(DateTime, nullable=True)
    notification_access = Column(Boolean, nullable=True)
    listener_connected  = Column(Boolean, nullable=True)
    battery_exempt      = Column(Boolean, nullable=True)
    queued              = Column(Integer, nullable=True)
    last_sent_at        = Column(DateTime, nullable=True)
    app_version         = Column(String, nullable=True)
    android_sdk         = Column(Integer, nullable=True)
    health_notified_state = Column(String, nullable=True)   # last problem guardians were pushed about
