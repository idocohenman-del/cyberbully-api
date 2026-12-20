from datetime import datetime
from typing import Optional, List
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

class TokenResponse(BaseModel):
    access_token: str
    token_type:   str = "bearer"
    role:         str
    user_id:      str

class FCMTokenUpdate(BaseModel):
    fcm_token: str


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
    source_app:   Optional[str] = None
    prob_bully:   Optional[float] = None
    is_bullying:  Optional[bool] = None

class MonitorRequest(BaseModel):
    """What the child's phone sends for every message notification."""
    text:       str = Field(max_length=2000)
    source_app: Optional[str] = Field(default=None, max_length=60)
    sender:     Optional[str] = Field(default=None, max_length=80)   # notification title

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
    model_config = {"from_attributes": True}
