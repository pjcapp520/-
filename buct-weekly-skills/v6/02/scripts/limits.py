"""Read unambiguous English, Chinese and symbolic numeric bounds for semantic review."""
from collections import Counter
from decimal import Decimal
import re
import unicodedata


OPERATORS = {
    "ge": ("greater than or equal to", "no less than", "not less than", "at least", "大于或等于", "大于等于", "不少于", "不小于", "不低于", "至少", "≥", ">="),
    "le": ("less than or equal to", "no more than", "not greater than", "at most", "小于或等于", "小于等于", "不多于", "不超过", "不大于", "不高于", "至多", "≤", "<="),
    "gt": ("strictly greater than", "greater than", "more than", "高于", "大于", "超过", ">"),
    "lt": ("strictly less than", "less than", "fewer than", "低于", "小于", "少于", "<"),
}
LOOKUP = {item: kind for kind, phrases in OPERATORS.items() for item in phrases}
PHRASES = "|".join((r"(?<![a-z])" if p[0].isascii() and p[0].isalpha() else "") + re.escape(p)
                    for p in sorted(LOOKUP, key=len, reverse=True))
BOUND = re.compile(r"(" + PHRASES + r")\s*(?:[为是]\s*)?([+-]?(?:\d+(?:\.\d+)?|\.\d+)(?:e[+-]?\d+)?)", re.I)


def normalized(text):
    return " ".join(unicodedata.normalize("NFKC", text).lower().replace("−", "-").split())


def bounds(text):
    return Counter((LOOKUP[m.group(1)], Decimal(m.group(2))) for m in BOUND.finditer(normalized(text)))


def without_bounds(text):
    return BOUND.sub(" ", normalized(text))
