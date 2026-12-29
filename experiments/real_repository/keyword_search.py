"""Rank captured documents by text. The caller chooses which paths and text to include."""

import math
import re
from collections import Counter

TOK = re.compile(r"[a-z][a-z0-9]{2,}")
STOP = set(
    "the and for with from into that this when only keep verify add use support make after before then "
    "their its are not all change improve implement should existing".split()
)


def toks(text):
    return [
        w for w in TOK.findall(re.sub(r"([a-z])([A-Z])", r"\1 \2", text).lower()) if w not in STOP
    ]


def bm25(docs: dict[str, Counter], task: str, k1=1.5, b=0.75):
    n = len(docs)
    avg = sum(sum(c.values()) for c in docs.values()) / max(n, 1)
    q = sorted(set(toks(task)))
    df = {w: sum(1 for c in docs.values() if w in c) for w in q}
    scores = {}
    for p, c in docs.items():
        length = sum(c.values())
        s = 0.0
        for w in q:
            if c.get(w):
                s += (
                    math.log(1 + (n - df[w] + 0.5) / (df[w] + 0.5))
                    * c[w]
                    * (k1 + 1)
                    / (c[w] + k1 * (1 - b + b * length / avg))
                )
        if s:
            scores[p] = s
    return sorted(scores.items(), key=lambda kv: (-kv[1], kv[0]))[:100]
