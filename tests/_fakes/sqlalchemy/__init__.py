"""Fake SQLAlchemy: an in-memory subset with SQL-like NULL semantics.

Emulates what the API relies on: autoflush=False (pending objects are invisible to
queries until flush/commit), column defaults applied at flush, bulk delete/update,
and datetimes coming back naive (UTC) after commit, as with SQLite.
"""
from collections import defaultdict
from datetime import datetime, timezone

from . import exc  # noqa: F401

_STORE = defaultdict(list)          # model class -> list of rows (flushed)


def _norm(v):
    if isinstance(v, datetime) and v.tzinfo is not None:
        return v.astimezone(timezone.utc).replace(tzinfo=None)
    return v


class _Type:
    def __init__(self, *a, **k):
        pass


class String(_Type): pass        # noqa: E701
class Float(_Type): pass         # noqa: E701
class Boolean(_Type): pass       # noqa: E701
class DateTime(_Type): pass      # noqa: E701
class Integer(_Type): pass       # noqa: E701


class ForeignKey:
    def __init__(self, target, **k):
        self.target = target


# ── expressions ───────────────────────────────────────────────────────────────

class _Expr:
    def __and__(self, other):
        return _Bool("and", [self, other])

    def __or__(self, other):
        return _Bool("or", [self, other])


class _Bool(_Expr):
    def __init__(self, op, parts):
        self.op, self.parts = op, parts

    def evaluate(self, row):
        vals = (p.evaluate(row) for p in self.parts)
        return all(vals) if self.op == "and" else any(vals)


class _Cmp(_Expr):
    def __init__(self, left, op, right):
        self.left, self.op, self.right = left, op, right

    def evaluate(self, row):
        a = _norm(self.left.value(row))
        b = self.right
        b = [_norm(x) for x in b] if self.op == "in" else _norm(b)
        op = self.op
        if op == "eq":
            return a is None if b is None else (a is not None and a == b)
        if op == "ne":
            return a is not None if b is None else (a is not None and a != b)
        if op == "is":
            return a is b
        if op == "isnot":
            return a is not b
        if op == "in":
            return a is not None and a in b
        if a is None or b is None:
            return False                     # SQL: comparisons with NULL are not true
        return {"lt": a < b, "le": a <= b, "gt": a > b, "ge": a >= b}[op]


class _Operand:
    def __eq__(self, o): return _Cmp(self, "eq", o)        # noqa: E704
    def __ne__(self, o): return _Cmp(self, "ne", o)        # noqa: E704
    def __lt__(self, o): return _Cmp(self, "lt", o)        # noqa: E704
    def __le__(self, o): return _Cmp(self, "le", o)        # noqa: E704
    def __gt__(self, o): return _Cmp(self, "gt", o)        # noqa: E704
    def __ge__(self, o): return _Cmp(self, "ge", o)        # noqa: E704
    def is_(self, o): return _Cmp(self, "is", o)           # noqa: E704
    def isnot(self, o): return _Cmp(self, "isnot", o)      # noqa: E704
    is_not = isnot
    def in_(self, vals): return _Cmp(self, "in", list(vals))   # noqa: E704
    def desc(self): return _Order(self, True)              # noqa: E704
    def asc(self): return _Order(self, False)              # noqa: E704
    __hash__ = object.__hash__


class _Order:
    def __init__(self, col, desc):
        self.col, self.desc = col, desc


class Column(_Operand):
    def __init__(self, *args, primary_key=False, default=None, nullable=True, index=False,
                 unique=False, **kw):
        self.primary_key, self.default, self.unique, self.nullable = primary_key, default, unique, nullable
        self.name = None

    def __set_name__(self, owner, name):
        self.name = name
        owner.__columns__ = dict(getattr(owner, "__columns__", {}), **{name: self})

    def __get__(self, obj, owner=None):
        return self if obj is None else obj.__dict__.get(self.name)

    def __set__(self, obj, value):
        obj.__dict__[self.name] = value

    def value(self, row):
        return row.__dict__.get(self.name)


class _Func(_Operand):
    def __init__(self, name, arg):
        self.name, self.arg = name, arg

    def value(self, row):
        v = self.arg.value(row)
        return None if v is None else getattr(str(v), self.name)()


class _FuncNS:
    def __getattr__(self, name):
        return lambda arg: _Func(name, arg)


func = _FuncNS()


def or_(*conds):
    return _Bool("or", list(conds))


def and_(*conds):
    return _Bool("and", list(conds))


def text(sql):
    return sql


def inspect(engine):
    raise NotImplementedError("fake sqlalchemy: migrations are only tested with the real package")


class _Engine:
    def __init__(self, url):
        self.url = url

    def connect(self):
        raise NotImplementedError("fake sqlalchemy has no SQL connection")


def create_engine(url, **kw):
    return _Engine(url)
