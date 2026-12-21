from . import _STORE, _norm, exc
from datetime import datetime


class _Metadata:
    def create_all(self, bind=None):
        pass

    def drop_all(self, bind=None):
        _STORE.clear()


def declarative_base():
    class Base:
        metadata = _Metadata()

        def __init__(self, **kw):
            cols = getattr(type(self), "__columns__", {})
            for k, v in kw.items():
                if k not in cols:
                    raise TypeError(f"{k!r} is an invalid keyword argument for {type(self).__name__}")
                setattr(self, k, v)
    return Base


class Query:
    def __init__(self, session, model, conds=(), orders=(), limit=None):
        self.s, self.model, self.conds, self.orders, self._limit = session, model, list(conds), list(orders), limit

    def _copy(self, **kw):
        d = dict(conds=self.conds, orders=self.orders, limit=self._limit)
        d.update(kw)
        return Query(self.s, self.model, **d)

    def filter(self, *conds):
        return self._copy(conds=self.conds + list(conds))

    def filter_by(self, **kw):
        cols = self.model.__columns__
        return self.filter(*[cols[k] == v for k, v in kw.items()])

    def order_by(self, *orders):
        return self._copy(orders=self.orders + list(orders))

    def limit(self, n):
        return self._copy(limit=n)

    def _rows(self):
        rows = [r for r in _STORE[self.model] if all(c.evaluate(r) for c in self.conds)]
        for o in reversed(self.orders):
            col, desc = (o.col, o.desc) if hasattr(o, "col") else (o, False)
            # SQLite: NULLs sort first ascending, last descending
            def key(r, col=col):
                v = _norm(col.value(r))
                return (False, 0) if v is None else (True, v)
            rows.sort(key=key, reverse=desc)
        return rows[: self._limit] if self._limit is not None else rows

    def all(self):
        return self._rows()

    def first(self):
        rows = self._copy(limit=1)._rows()
        return rows[0] if rows else None

    def one(self):
        rows = self._rows()
        if len(rows) != 1:
            raise exc.NoResultFound(f"expected one row, got {len(rows)}")
        return rows[0]

    def one_or_none(self):
        rows = self._rows()
        if len(rows) > 1:
            raise exc.MultipleResultsFound("more than one row")
        return rows[0] if rows else None

    def count(self):
        return len(self._rows())

    def delete(self, synchronize_session=None):
        rows = self._rows()
        ids = {id(r) for r in rows}
        _STORE[self.model][:] = [r for r in _STORE[self.model] if id(r) not in ids]
        return len(rows)

    def update(self, values, synchronize_session=None):
        rows = self._rows()
        for r in rows:
            for k, v in values.items():
                setattr(r, k if isinstance(k, str) else k.name, v)
        return len(rows)


class Session:
    def __init__(self, **kw):
        self._new, self._deleted = [], []

    def add(self, obj):
        if obj not in self._new and obj not in _STORE[type(obj)]:
            self._new.append(obj)

    def delete(self, obj):
        if obj in self._new:
            self._new.remove(obj)
        else:
            self._deleted.append(obj)

    def flush(self):
        for obj in self._new:
            model = type(obj)
            for name, col in model.__columns__.items():
                if obj.__dict__.get(name) is None and col.default is not None:
                    obj.__dict__[name] = col.default() if callable(col.default) else col.default
            for name, col in model.__columns__.items():
                if (col.unique or col.primary_key) and obj.__dict__.get(name) is not None:
                    if any(r.__dict__.get(name) == obj.__dict__[name] for r in _STORE[model]):
                        raise exc.IntegrityError(f"UNIQUE constraint failed: {model.__name__}.{name}")
                if not col.nullable and not col.primary_key and obj.__dict__.get(name) is None:
                    raise exc.IntegrityError(f"NOT NULL constraint failed: {model.__name__}.{name}")
            _STORE[model].append(obj)
        self._new = []
        for obj in self._deleted:
            rows = _STORE[type(obj)]
            if obj in rows:
                rows.remove(obj)
        self._deleted = []

    def commit(self):
        self.flush()
        # SQLite hands datetimes back without a timezone after the commit expires them.
        for rows in _STORE.values():
            for r in rows:
                for k, v in list(r.__dict__.items()):
                    if isinstance(v, datetime) and v.tzinfo is not None:
                        r.__dict__[k] = _norm(v)

    def rollback(self):
        self._new, self._deleted = [], []

    def refresh(self, obj):
        pass

    def expire_all(self):
        pass

    def close(self):
        self.rollback()

    def query(self, model):
        return Query(self, model)

    def get(self, model, ident):
        return next((r for r in _STORE[model] if r.__dict__.get("id") == ident), None)


def sessionmaker(autocommit=False, autoflush=False, bind=None, **kw):
    return lambda: Session()
