"""Near-duplicate filter: character 5-gram Jaccard on normalised text.
NearDup(existing_texts).add(text) -> True if kept (Jaccard < threshold vs everything seen)."""
import re
from collections import defaultdict


def norm(x):
    return re.sub(r"\s+", " ", re.sub(r"[^a-z0-9 ]", "", str(x).lower())).strip()


def grams(t, n=5):
    t = norm(t)
    return {t[i:i + n] for i in range(max(1, len(t) - n + 1))} if t else set()


class NearDup:
    def __init__(self, existing=(), threshold=0.7):
        self.th = threshold
        self.sets = []
        self.index = defaultdict(set)
        self.dropped = 0
        for t in existing:
            self._insert(grams(t))

    def _insert(self, g):
        i = len(self.sets)
        self.sets.append(g)
        for x in g:
            self.index[x].add(i)

    def is_dup(self, g):
        if not g:
            return True
        cand = defaultdict(int)
        for x in g:
            for i in self.index.get(x, ()):
                cand[i] += 1
        for i, inter in cand.items():
            if inter / (len(g) + len(self.sets[i]) - inter) >= self.th:
                return True
        return False

    def add(self, text):
        g = grams(text)
        if self.is_dup(g):
            self.dropped += 1
            return False
        self._insert(g)
        return True
