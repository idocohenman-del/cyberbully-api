class HTTPAuthorizationCredentials:
    def __init__(self, scheme="Bearer", credentials=""):
        self.scheme, self.credentials = scheme, credentials


class HTTPBearer:
    def __init__(self, auto_error=True, **kw):
        self.auto_error = auto_error

    def __call__(self, request):   # not used by the direct tests
        raise NotImplementedError
