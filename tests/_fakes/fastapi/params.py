class _Param:
    def __init__(self, default=..., **kw):
        self.default, self.kw = default, kw


class Query(_Param):
    pass


class Body(_Param):
    pass


class Depends:
    def __init__(self, dependency=None):
        self.dependency = dependency
