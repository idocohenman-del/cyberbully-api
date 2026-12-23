"""HTTP errors with a stable machine `code` next to the English `detail`.

    raise ApiError(404, "invite code not found", "invite_not_found")
    -> 404 {"detail": "invite code not found", "code": "invite_not_found"}

`detail` stays exactly as before (older apps match its English words); new apps should
match `code` instead. main.py registers the handler that adds `code` to the body.
The list of codes is in docs/API_CHANGES.md ("Error codes").
"""
from fastapi import HTTPException

# Every code the server sends. Tests check that each ApiError uses one of these, so a typo
# can't ship a code the app doesn't know.
CODES = {
    # auth / sessions
    "invalid_credentials", "email_taken", "invalid_role", "rate_limited", "login_locked",
    "invalid_token", "session_revoked", "user_not_found", "invalid_refresh_token",
    "refresh_reused", "session_expired", "wrong_password", "same_password",
    "device_revoked", "device_scope",
    # roles
    "guardian_only", "child_only", "owner_only",
    # family / join / child link
    "no_family", "invite_not_found", "already_in_family", "profile_missing", "id_mismatch",
    "not_linked", "child_not_in_family", "already_owner",
    # check-ins
    "checkins_disabled", "checkin_daily_limit", "already_answered",
    # generic
    "not_found", "invalid_settings", "too_many_children", "payload_too_large",
    # model
    "model_unavailable", "model_error",
}

# What the client sees when the model is down. The real reason (folder, repo, exception) is
# only logged: it named server paths before.
MODEL_UNAVAILABLE = "the model is not available right now, try again shortly"


def model_unavailable() -> "ApiError":
    return ApiError(503, MODEL_UNAVAILABLE, "model_unavailable")


class ApiError(HTTPException):
    def __init__(self, status_code: int, detail: str, code: str, headers: dict = None):
        super().__init__(status_code, detail, headers=headers)
        self.code = code

    def body(self) -> dict:
        return {"detail": self.detail, "code": self.code}


def install(app) -> None:
    """Adds `code` to the JSON body of every ApiError. Other errors are untouched."""
    from fastapi.responses import JSONResponse

    @app.exception_handler(ApiError)
    async def _api_error(request, exc: ApiError):   # noqa: ARG001
        return JSONResponse(exc.body(), status_code=exc.status_code, headers=exc.headers)
