"""Find public job boards (Greenhouse, Lever, Ashby, SmartRecruiters) for the top H-1B sponsors.

Reads data/sponsors.csv, tries a few slug spellings of each employer name on each board API,
and writes the hits to data/boards.yaml. Employers with no board found are listed in
data/unmapped_sponsors.csv (usually Workday / custom sites; add those to radar/companies.yaml by hand).
"""
import csv
import os
import re
import time

import requests
import yaml

from common import DATA, norm

TOP_N = int(os.environ.get("DISCOVER_TOP_N", "400"))
UA = {"User-Agent": "Mozilla/5.0 (job-radar; personal job search)"}
APIS = {
    "greenhouse": "https://boards-api.greenhouse.io/v1/boards/{s}/jobs",
    "lever": "https://api.lever.co/v0/postings/{s}?mode=json&limit=1",
    "ashby": "https://api.ashbyhq.com/posting-api/job-board/{s}",
    "smartrecruiters": "https://api.smartrecruiters.com/v1/companies/{s}/postings?limit=1",
}


def slugs(name):
    k = norm(name)
    words = k.split()
    if not words:
        return []
    out = ["".join(words), "-".join(words), words[0]]
    if len(words) > 1:
        out.append(words[0] + words[1])
    return list(dict.fromkeys(s for s in out if len(s) >= 3))


def has_jobs(ats, s):
    try:
        r = requests.get(APIS[ats].format(s=s), headers=UA, timeout=20)
    except requests.RequestException:
        return False
    if r.status_code != 200:
        return False
    try:
        j = r.json()
    except ValueError:
        return False
    if ats == "greenhouse":
        return bool(j.get("jobs"))
    if ats == "lever":
        return isinstance(j, list) and len(j) > 0
    if ats == "ashby":
        return bool(j.get("jobs"))
    return j.get("totalFound", 0) > 0


def main():
    sponsors = list(csv.DictReader(open(os.path.join(DATA, "sponsors.csv"), encoding="utf-8")))[:TOP_N]
    curated = yaml.safe_load(open(os.path.join(os.path.dirname(__file__), "companies.yaml"))) or []
    known = {norm(c["company"]) for c in curated}
    path = os.path.join(DATA, "boards.yaml")
    boards = yaml.safe_load(open(path)) if os.path.exists(path) else []
    boards = boards or []
    known |= {norm(b["company"]) for b in boards}
    unmapped = []
    for sp in sponsors:
        name = sp["employer"]
        if norm(name) in known:
            continue
        hit = None
        for s in slugs(name):
            for ats in APIS:
                if has_jobs(ats, s):
                    hit = {"company": name, "ats": ats, "slug": s, "verified": False,
                           "eng_lcas": int(sp["eng_lcas"])}
                    break
                time.sleep(0.15)
            if hit:
                break
        if hit:
            boards.append(hit)
            known.add(norm(name))
            print("found", hit, flush=True)
        else:
            unmapped.append(sp)
    yaml.safe_dump(boards, open(path, "w"), sort_keys=False, allow_unicode=True)
    with open(os.path.join(DATA, "unmapped_sponsors.csv"), "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["employer", "eng_lcas", "lane_title_lcas", "top_titles", "top_states"])
        for sp in unmapped:
            w.writerow([sp["employer"], sp["eng_lcas"], sp["lane_title_lcas"], sp["top_titles"], sp["top_states"]])
    print(f"boards: {len(boards)}  unmapped: {len(unmapped)}")


if __name__ == "__main__":
    main()
