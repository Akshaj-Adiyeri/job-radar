import csv
import os
import re

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA = os.path.join(ROOT, "data")
SUFFIX = r"\b(inc|incorporated|llc|l\.l\.c|corp|corporation|co|company|ltd|limited|lp|llp|plc|pllc|na|n\.a|usa|us|u\.s\.a?|america|americas|north america|holdings|group|the|of)\b"


def norm(name):
    s = re.sub(r"[^a-z0-9 ]", " ", (name or "").lower().replace("&", " and "))
    s = re.sub(SUFFIX, " ", s)
    return re.sub(r"\s+", " ", s).strip()


def load_sponsors():
    path = os.path.join(DATA, "sponsors.csv")
    out = {}
    if os.path.exists(path):
        for r in csv.DictReader(open(path, encoding="utf-8")):
            out[r["key"]] = r
    return out


def sponsor_for(company, sponsors):
    k = norm(company)
    if k in sponsors:
        return sponsors[k]
    first = k.split(" ")[0] if k else ""
    for key, r in sponsors.items():
        if first and len(first) > 3 and (key.startswith(first + " ") or key == first):
            return r
    return None
