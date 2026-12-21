class HTTPAuthorizationCredentials:
    def __init__(self, scheme="Bearer", credentials=""):
        self.scheme, self.credentials = scheme, credentials


class HTTPBearer:
    def __init__(self, auto_error=True, **kw):
        self.auto_error = auto_error

    def __call__(self, request):
        from . import HTTPException
        auth = request.headers.get("authorization", "")
        scheme, _, cred = auth.partition(" ")
        if not auth or scheme.lower() != "bearer" or not cred:
            if self.auto_error:
                raise HTTPException(403, "Not authenticated")
            return None
        return HTTPAuthorizationCredentials(scheme=scheme, credentials=cred)
