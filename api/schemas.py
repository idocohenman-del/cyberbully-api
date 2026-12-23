from datetime import datetime
from typing import Literal, Optional, List
from pydantic import BaseModel, Field, field_validator


# ── Auth ──────────────────────────────────────────────────────────────────────

class RegisterRequest(BaseModel):
    email:      str = Field(max_length=254)
    password:   str = Field(min_length=8, max_length=128)
    role:       str
    first_name: str = Field(min_length=1, max_length=50)
    last_name:  str = Field(min_length=1, max_length=50)
    id_number:  str = Field(max_length=12)

    @field_validator("email")
    @classmethod
    def _email(cls, v: str) -> str:
        v = v.strip().lower()
        if "@" not in v or "." not in v.split("@")[-1]:
            raise ValueError("invalid email")
        return v

class LoginRequest(BaseModel):
    email:    str = Field(max_length=254)
    password: str = Field(max_length=128)
    device:   Optional[str] = Field(default=None, max_length=60)   # "Pixel 7", shown in sessions

class TokenResponse(BaseModel):
    access_token:  str
    token_type:    str = "bearer"
    role:          str
    user_id:       str
    # v3 (additive): exchange at POST /auth/refresh before access_token expires
    refresh_token: Optional[str] = None
    expires_in:    Optional[int] = None    # seconds until access_token expires

class FCMTokenUpdate(BaseModel):
    fcm_token: str = Field(max_length=4096)
    # "en" / "he" (or a tag like "he-IL"): the language of this user's pushes. Optional:
    # without it the request's Accept-Language is used; with neither, nothing changes.
    language: Optional[str] = Field(default=None, max_length=16)

class RefreshRequest(BaseModel):
    refresh_token: str = Field(min_length=20, max_length=200)

class LogoutRequest(BaseModel):
    refresh_token: str = Field(min_length=20, max_length=200)
    fcm_token:     Optional[str] = Field(default=None, max_length=4096)  # this device's; stops its pushes

class PasswordChangeRequest(BaseModel):
    current_password: str = Field(max_length=128)
    new_password:     str = Field(min_length=8, max_length=128)

class AccountDeleteRequest(BaseModel):
    password: str = Field(max_length=128)
    confirm:  Literal["DELETE"]           # typed by the user, guards against a mis-tap


# ── Classify ──────────────────────────────────────────────────────────────────

class ClassifyRequest(BaseModel):
    text: str = Field(max_length=2000)

class ClassifyResponse(BaseModel):
    label:       str
    is_bullying: bool
    prob_bully:  float
    confidence:  float
    categories:  dict = {}
    flagged:     List[str] = []
    severity:    int = 0


# ── Family ────────────────────────────────────────────────────────────────────

class FamilyCreateResponse(BaseModel):
    family_id:   str
    invite_code: str

class FamilyJoinRequest(BaseModel):
    invite_code: str = Field(max_length=16)

class RegisteredChildRequest(BaseModel):
    first_name: str = Field(min_length=1, max_length=50)
    last_name:  str = Field(min_length=1, max_length=50)
    id_number:  str = Field(min_length=5, max_length=12)

class RegisteredChildResponse(BaseModel):
    id:              str
    first_name:      str
    last_name:       str
    id_number:       str
    linked_child_id: Optional[str] = None
    model_config = {"from_attributes": True}


# ── Alerts ────────────────────────────────────────────────────────────────────

class AlertCreateRequest(BaseModel):
    """Old app versions. prob_bully / is_bullying are ignored: the server decides."""
    message_text: str = Field(max_length=2000)
    source_app:   Optional[str] = Field(default=None, max_length=200)   # stored cut to 60, like /monitor
    prob_bully:   Optional[float] = None
    is_bullying:  Optional[bool] = None

class MonitorRequest(BaseModel):
    """What the child's phone sends for every message notification."""
    text:       str = Field(max_length=2000)
    source_app: Optional[str] = Field(default=None, max_length=60)
    sender:     Optional[str] = Field(default=None, max_length=80)   # notification title

class MonitorBatchItem(BaseModel):
    """One queued message from the phone's native sender (Pipeline.kt)."""
    client_id:  str = Field(min_length=1, max_length=64)     # the phone's id, echoed back
    posted_at:  Optional[str] = Field(default=None, max_length=40)   # ISO 8601, when the phone saw it
    text:       str = Field(max_length=2000)
    source_app: Optional[str] = Field(default=None, max_length=60)
    sender:     Optional[str] = Field(default=None, max_length=80)

class MonitorBatchRequest(BaseModel):
    items: List[MonitorBatchItem] = Field(min_length=1, max_length=50)

class AlertHelpRequest(BaseModel):
    """POST /alerts/help (alias of /checkins/help kind=help). Longer notes are cut to 140."""
    note: Optional[str] = Field(default=None, max_length=200)

class AlertResponse(BaseModel):
    id:               str
    child_id:         str
    child_first_name: Optional[str] = None
    message_text:     str
    source_app:       Optional[str]
    prob_bully:       float
    is_bullying:      bool
    categories:       List[str] = []
    severity:         int = 2
    sender:           Optional[str] = None
    repeated:         bool = False
    timestamp:        datetime
    is_read:          bool
    # v3 (additive)
    status:           str = "new"           # new / seen / resolved / false_positive
    guardian_note:    Optional[str] = None
    scores:           dict = {}             # {category: probability} for the flagged categories
    is_test:          bool = False          # from the child's "Test protection" button
    model_config = {"from_attributes": True}

class AlertStatusUpdate(BaseModel):
    # "open" (Round 3) = the app's "reopen"; stored as "seen"
    status:     Literal["new", "seen", "resolved", "false_positive", "open"]
    note:       Optional[str] = Field(default=None, max_length=200)
    share_text: bool = False     # copy the message into the retraining set (explicit opt-in)


# ── Family admin (v3) ─────────────────────────────────────────────────────────

class GuardianJoinRequest(BaseModel):
    code: str = Field(min_length=6, max_length=16)


# ── Check-ins (v3) ────────────────────────────────────────────────────────────

class CheckInCreate(BaseModel):
    child_id:    str = Field(max_length=64)
    template_id: Optional[str] = Field(default=None, max_length=32)
    message:     Optional[str] = Field(default=None, max_length=200)

class CheckInReply(BaseModel):
    response: Literal["ok", "talk", "help"]
    note:     Optional[str] = Field(default=None, max_length=140)

class HelpSignal(BaseModel):
    kind: Literal["ok", "help"]
    note: Optional[str] = Field(default=None, max_length=140)
