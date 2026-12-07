"""Scan every known job board, keep roles that fit Akshaj's filters, and publish what is new.

Outputs (committed by the workflow):
  data/postings.csv   every matching posting ever seen, with first_seen date (dedupe source)
  data/latest.md      postings first seen in the last 3 days, best first (read by the morning brief)
  data/latest.csv     same rows as latest.md
  data/board_status.md  boards that failed this run, so they can be fixed
"""
import csv
import datetime as dt
import os
import re
import sys
import time
import traceback

import yaml

from boards import FETCHERS
from common import DATA, load_sponsors, sponsor_for

HERE = os.path.dirname(os.path.abspath(__file__))
CFG = yaml.safe_load(open(os.path.join(HERE, "config.yaml")))
RX = {k: [re.compile(p, re.I) for p in CFG[k]] for k in
      ("title_include", "title_exclude", "entry_signals", "hard_exclude_text", "flag_text", "non_us_markers", "us_markers")}
FIELDS = ["first_seen", "score", "company", "title", "location", "posted", "flags", "sponsor_eng_lcas",
          "sponsor_lane_lcas", "ats", "url", "id"]


def any_rx(key, s):
    return any(r.search(s or "") for r in RX[key])


CC_TAIL = re.compile(r",[^,]+,\s*([a-z]{2})\s*$")  # SmartRecruiters style "City, Region, cc" (lowercase country code)


def is_us(loc):
    if not loc:
        return True
    m = CC_TAIL.search(loc)
    if m:
        return m.group(1) == "us"
    if any_rx("non_us_markers", loc) and not re.search(r"united states|\busa\b", loc, re.I):
        return False
    if any_rx("us_markers", loc):
        return True
    return not any_rx("non_us_markers", loc)


def keep(p):
    t = p["title"]
    if not any_rx("title_include", t) or any_rx("title_exclude", t):
        return False
    if not re.search(r"engineer|intern|co-?op|graduate|rotation|program|scientist|analyst", t, re.I):
        return False
    if not is_us(p["location"]):
        return False
    if p.get("text") and any_rx("hard_exclude_text", p["text"]):
        return False
    if p.get("posted"):
        try:
            age = (dt.date.today() - dt.date.fromisoformat(p["posted"])).days
            if age > CFG["max_age_days"]:
                return False
        except ValueError:
            pass
    return True


def score(p, sp):
    s = 0
    if any_rx("entry_signals", p["title"]):
        s += 3
    if re.search(r"thermal|cfd|computational fluid|simulation|aerodynam|heat transfer", p["title"], re.I):
        s += 3
    elif re.search(r"mechanical|hvac|facilit|fluid|propulsion", p["title"], re.I):
        s += 1
    if sp:
        n = int(sp.get("eng_lcas") or 0)
        s += 3 if n >= 20 else 2 if n >= 5 else 1
    if p.get("text") and any_rx("flag_text", p["text"]):
        s -= 4
    return s


def main():
    today = dt.date.today().isoformat()
    boards = yaml.safe_load(open(os.path.join(HERE, "companies.yaml"))) or []
    extra = os.path.join(DATA, "boards.yaml")
    if os.path.exists(extra):
        boards += yaml.safe_load(open(extra)) or []
    sponsors = load_sponsors()

    path = os.path.join(DATA, "postings.csv")
    seen = {}
    if os.path.exists(path):
        for r in csv.DictReader(open(path, encoding="utf-8")):
            seen[r["id"]] = r

    failures, checked = [], 0
    for b in boards:
        if b["ats"] == "workday":
            time.sleep(5)
        try:
            posts = FETCHERS[b["ats"]](b)
            checked += 1
        except Exception as e:  # report and continue
            failures.append((b["company"], b["ats"], b.get("slug") or b.get("site") or b.get("host"),
                             f"{type(e).__name__}: {str(e)[:120]}"))
            continue
        for p in posts:
            if p["id"] in seen or not keep(p):
                continue
            sp = sponsor_for(p["company"], sponsors)
            flags = []
            if p.get("text") and any_rx("flag_text", p["text"]):
                flags.append("sponsorship/export wording - check")
            if not p.get("text"):
                flags.append("description not checked")
            seen[p["id"]] = dict(first_seen=today, score=score(p, sp), company=p["company"], title=p["title"],
                                 location=p["location"], posted=p["posted"], flags="; ".join(flags),
                                 sponsor_eng_lcas=(sp or {}).get("eng_lcas", ""),
                                 sponsor_lane_lcas=(sp or {}).get("lane_title_lcas", ""),
                                 ats=b["ats"], url=p["url"], id=p["id"])

    os.makedirs(DATA, exist_ok=True)
    rows = sorted(seen.values(), key=lambda r: (r["first_seen"], int(r["score"])), reverse=True)
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, FIELDS)
        w.writeheader()
        w.writerows(rows)

    cutoff = (dt.date.today() - dt.timedelta(days=3)).isoformat()
    recent = sorted([r for r in rows if r["first_seen"] >= cutoff], key=lambda r: -int(r["score"]))
    with open(os.path.join(DATA, "latest.csv"), "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, FIELDS)
        w.writeheader()
        w.writerows(recent)
    with open(os.path.join(DATA, "latest.md"), "w", encoding="utf-8") as f:
        f.write(f"# job-radar: new matching postings (first seen {cutoff} to {today})\n\n")
        f.write(f"Boards checked: {checked} ok, {len(failures)} failed. Score = entry-level + lane fit + sponsor history.\n\n")
        f.write("| Score | First seen | Company | Role | Location | Posted | Sponsor eng LCAs | Flags | Link |\n")
        f.write("|---|---|---|---|---|---|---|---|---|\n")
        for r in recent:
            f.write(f"| {r['score']} | {r['first_seen']} | {r['company']} | {r['title']} | {r['location']} | "
                    f"{r['posted']} | {r['sponsor_eng_lcas']} | {r['flags']} | {r['url']} |\n")
    with open(os.path.join(DATA, "board_status.md"), "w", encoding="utf-8") as f:
        f.write(f"# Board status {today}\n\n{checked} boards OK, {len(failures)} failed.\n\n")
        for c, a, s, e in failures:
            f.write(f"- {c} ({a}: {s}): {e}\n")
    print(f"ok={checked} failed={len(failures)} new_recent={len(recent)}")


if __name__ == "__main__":
    try:
        main()
    except Exception:
        traceback.print_exc()
        sys.exit(1)
