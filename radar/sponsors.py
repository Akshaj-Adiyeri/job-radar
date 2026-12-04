"""Build data/sponsors.csv from the U.S. Department of Labor H-1B LCA disclosure files.

Counts CERTIFIED LCAs per employer for engineering occupations close to Akshaj's lanes
(aerospace, mechanical, industrial, chemical, materials, environmental, "engineers, all other")
over the most recent four quarterly files that exist. Run weekly by GitHub Actions.
"""
import collections
import csv
import datetime as dt
import io
import os
import sys

import openpyxl
import requests

from common import DATA, norm

SOC = {"17-2011": "aerospace", "17-2141": "mechanical", "17-2199": "eng_other", "17-2112": "industrial",
       "17-2041": "chemical", "17-2131": "materials", "17-2081": "environmental"}
LANE_WORDS = ("thermal", "cfd", "simulation", "aerodynam", "heat transfer", "hvac", "facilit", "fluid", "cae")
URL = "https://www.dol.gov/sites/dolgov/files/ETA/oflc/pdfs/LCA_Disclosure_Data_FY{fy}_Q{q}.xlsx"


def recent_files(n=4):
    today = dt.date.today()
    fy = today.year + (1 if today.month >= 10 else 0)
    cands = [(y, q) for y in range(fy, fy - 3, -1) for q in (4, 3, 2, 1)]
    found = []
    for y, q in cands:
        url = URL.format(fy=y, q=q)
        try:
            h = requests.head(url, timeout=30, allow_redirects=True, headers={"User-Agent": "Mozilla/5.0"})
            if h.status_code == 200 and int(h.headers.get("content-length", "0") or 0) > 1_000_000:
                found.append(url)
        except requests.RequestException:
            pass
        if len(found) == n:
            break
    return found


def main():
    files = recent_files()
    if not files:
        sys.exit("no DOL files reachable")
    agg = collections.defaultdict(lambda: {"name": "", "total": 0, "lane": 0, "titles": collections.Counter(),
                                           "states": collections.Counter(), "soc": collections.Counter()})
    for url in files:
        print("downloading", url, flush=True)
        r = requests.get(url, timeout=600, headers={"User-Agent": "Mozilla/5.0"})
        r.raise_for_status()
        wb = openpyxl.load_workbook(io.BytesIO(r.content), read_only=True)
        ws = wb.active
        rows = ws.iter_rows(values_only=True)
        hdr = [str(h or "").strip().upper() for h in next(rows)]
        col = lambda *names: next((hdr.index(n) for n in names if n in hdr), None)
        c_status, c_emp, c_soc, c_title = col("CASE_STATUS"), col("EMPLOYER_NAME"), col("SOC_CODE"), col("JOB_TITLE")
        c_state = col("WORKSITE_STATE", "WORKSITE_STATE_1")
        for row in rows:
            status = str(row[c_status] or "")
            if not status.upper().startswith("CERTIFIED"):
                continue
            soc = str(row[c_soc] or "")[:7]
            title = str(row[c_title] or "").lower()
            if soc not in SOC and not any(w in title for w in LANE_WORDS):
                continue
            emp = str(row[c_emp] or "")
            k = norm(emp)
            if not k:
                continue
            a = agg[k]
            a["name"] = a["name"] or emp.title()
            a["total"] += 1
            a["lane"] += any(w in title for w in LANE_WORDS)
            a["titles"][title] += 1
            a["soc"][SOC.get(soc, "lane_title")] += 1
            if c_state is not None and row[c_state]:
                a["states"][str(row[c_state])] += 1
        wb.close()
    os.makedirs(DATA, exist_ok=True)
    with open(os.path.join(DATA, "sponsors.csv"), "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["key", "employer", "eng_lcas", "lane_title_lcas", "top_titles", "top_states", "by_occupation"])
        for k, a in sorted(agg.items(), key=lambda kv: -kv[1]["total"]):
            if a["total"] < 3:
                continue
            w.writerow([k, a["name"], a["total"], a["lane"],
                        "; ".join(t for t, _ in a["titles"].most_common(4)),
                        " ".join(s for s, _ in a["states"].most_common(4)),
                        " ".join(f"{s}:{n}" for s, n in a["soc"].most_common())])
    print("employers:", sum(1 for a in agg.values() if a["total"] >= 3), "files:", files)


if __name__ == "__main__":
    main()
