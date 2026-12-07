"""Build data/sponsors.csv from the U.S. Department of Labor H-1B LCA disclosure files.

Counts CERTIFIED LCAs per employer for engineering occupations close to Akshaj's lanes
(aerospace, mechanical, industrial, chemical, materials, environmental, "engineers, all other")
over the latest cumulative file of each of the last two fiscal years. Run weekly by GitHub Actions.
"""
import collections
import csv
import datetime as dt
import io
import os
import re
import sys

import openpyxl
import requests

from common import DATA, norm

SOC = {"17-2011": "aerospace", "17-2141": "mechanical", "17-2199": "eng_other", "17-2112": "industrial",
       "17-2041": "chemical", "17-2131": "materials", "17-2081": "environmental"}
LANE_WORDS = ("thermal", "cfd", "simulation", "aerodynam", "heat transfer", "hvac", "facilit", "fluid", "cae")
PAGE = "https://www.dol.gov/agencies/eta/foreign-labor/performance"
HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) "
                  "Chrome/131.0 Safari/537.36",
    "Accept": "text/html,application/xhtml+xml,application/vnd.openxmlformats-officedocument.spreadsheetml.sheet,*/*",
    "Accept-Language": "en-US,en;q=0.9",
}
FILE_RE = re.compile(r'href="([^"]*LCA_Disclosure_Data_FY(\d{4})_Q(\d)\.xlsx)"', re.I)
# DOL has moved these files before; try every known location when the page can't be read.
PATTERNS = [
    "https://www.dol.gov/media/LCA_Disclosure_Data_FY{fy}_Q{q}.xlsx",
    "https://www.dol.gov/sites/dolgov/files/ETA/oflc/pdfs/LCA_Disclosure_Data_FY{fy}_Q{q}.xlsx",
    "https://www.dol.gov/sites/dolgov/files/ETA/oflc/pdfs/FY{yy}Q{q}/LCA_Disclosure_Data_FY{fy}_Q{q}.xlsx",
]


def _ok(url):
    """True if url serves a real spreadsheet. Uses a streamed GET (DOL's CDN refuses some HEAD requests)."""
    try:
        with requests.get(url, headers=HEADERS, timeout=60, stream=True, allow_redirects=True) as r:
            ctype = r.headers.get("content-type", "")
            print(f"  probe {r.status_code} {ctype[:40]} {url}", flush=True)
            return r.status_code == 200 and "html" not in ctype.lower()
    except requests.RequestException as e:
        print(f"  probe error {type(e).__name__} {url}", flush=True)
        return False


def recent_files(n_years=2):
    """Latest cumulative file for each of the last n_years fiscal years.

    Each quarterly file is cumulative for its fiscal year (Q4 holds the whole year), so we take only
    the highest quarter per year. Summing Q1-Q4 of one year would count most cases several times.
    """
    links = {}
    try:
        html = requests.get(PAGE, headers=HEADERS, timeout=60).text
        for href, fy, q in FILE_RE.findall(html):
            url = href if href.startswith("http") else "https://www.dol.gov" + href
            fy, q = int(fy), int(q)
            if q > links.get(fy, (0, ""))[0]:
                links[fy] = (q, url)
        print("from DOL page:", {fy: v[1] for fy, v in links.items()}, flush=True)
    except requests.RequestException as e:
        print("could not read DOL page:", e, flush=True)

    today = dt.date.today()
    cur_fy = today.year + (1 if today.month >= 10 else 0)
    found = []
    for fy in range(cur_fy, cur_fy - 4, -1):
        cands = []
        if fy in links:
            cands.append(links[fy][1])
        for q in (4, 3, 2, 1):
            cands += [p.format(fy=fy, yy=str(fy)[2:], q=q) for p in PATTERNS]
        for url in dict.fromkeys(cands):
            if _ok(url):
                found.append(url)
                break
        if len(found) == n_years:
            break
    return found


def _load(src):
    """Workbook bytes from a URL or a local file path."""
    if os.path.exists(src):
        print("reading", src, flush=True)
        with open(src, "rb") as f:
            return f.read()
    print("downloading", src, flush=True)
    r = requests.get(src, timeout=900, headers=HEADERS)
    r.raise_for_status()
    return r.content


def main():
    # DOL's CDN refuses GitHub Actions IPs (HTTP 403), so the weekly run usually can't download.
    # Quarterly refresh: download the latest LCA_Disclosure_Data_FY*_Q*.xlsx files in a browser, then run
    #   python radar/sponsors.py path/to/FY2026_Q4.xlsx path/to/FY2025_Q4.xlsx
    # and commit data/sponsors.csv. Pass the latest cumulative file of each fiscal year only.
    files = sys.argv[1:] or recent_files()
    if not files:
        if os.path.exists(os.path.join(DATA, "sponsors.csv")):
            print("::warning::no DOL files reachable; keeping the existing data/sponsors.csv")
            sys.exit(0)
        sys.exit("no DOL files reachable (see probe lines above)")
    agg = collections.defaultdict(lambda: {"name": "", "total": 0, "lane": 0, "titles": collections.Counter(),
                                           "states": collections.Counter(), "soc": collections.Counter()})
    for url in files:
        wb = openpyxl.load_workbook(io.BytesIO(_load(url)), read_only=True)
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
    print("employers:", sum(1 for a in agg.values() if a["total"] >= 3), "files:", [os.path.basename(f) for f in files])


if __name__ == "__main__":
    main()
