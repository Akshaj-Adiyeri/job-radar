"""Fetchers for applicant-tracking-system job boards.

Every fetcher returns a list of dicts:
  {company, title, location, url, posted (YYYY-MM-DD or ""), id, text (description or "")}
and raises on network/format errors so scan.py can report the board as failing.
"""
import datetime as dt
import html
import re
import time

import requests

UA = {"User-Agent": "Mozilla/5.0 (job-radar; personal job search)", "Accept": "application/json, text/html"}
TIMEOUT = 30


def _retry(fn, waits=(0, 15, 45)):
    for wait in waits:
        if wait:
            time.sleep(wait)
        r = fn()
        if r.status_code not in (429, 500, 502, 503, 504):
            break
    r.raise_for_status()
    return r


def _get(url, **kw):
    return _retry(lambda: requests.get(url, headers=UA, timeout=TIMEOUT, **kw))


def _post(url, payload):
    # Workday often answers 429 to cloud IPs: one short retry, then give up so the run stays fast
    return _retry(lambda: requests.post(url, json=payload, headers={**UA, "Content-Type": "application/json"},
                                        timeout=TIMEOUT), waits=(0, 10))


def _strip(s):
    return re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", s or ""))).strip()


def _date(s):
    if not s:
        return ""
    if isinstance(s, (int, float)):
        return dt.datetime.utcfromtimestamp(s / (1000 if s > 1e11 else 1)).strftime("%Y-%m-%d")
    m = re.search(r"\d{4}-\d{2}-\d{2}", str(s))
    if m:
        return m.group(0)
    for fmt in ("%b %d, %Y", "%d %b %Y", "%m/%d/%Y"):
        try:
            return dt.datetime.strptime(str(s).strip(), fmt).strftime("%Y-%m-%d")
        except ValueError:
            pass
    m = re.search(r"(\d+)\+? days? ago", str(s), re.I)
    if m:
        return (dt.date.today() - dt.timedelta(days=int(m.group(1)))).isoformat()
    if re.search(r"today|yesterday|hours? ago", str(s), re.I):
        return dt.date.today().isoformat()
    return ""


def greenhouse_html(b, eu=False):
    host = "job-boards.eu.greenhouse.io" if eu else "job-boards.greenhouse.io"
    out, seen = [], set()
    for page in range(1, 6):
        t = _get(f"https://{host}/{b['slug']}?page={page}").text
        links = re.findall(r'href="(https://[^"]*?/' + re.escape(b["slug"]) + r'/jobs/(\d+)[^"]*)"[^>]*>(.*?)</a>', t, re.S)
        new = 0
        for href, jid, inner in links:
            if jid in seen:
                continue
            seen.add(jid); new += 1
            parts = [x for x in re.split(r"<[^>]+>", inner) if x.strip()]
            title = _strip(parts[0]) if parts else ""
            loc = _strip(parts[-1]) if len(parts) > 1 else ""
            out.append(dict(company=b["company"], title=title, location=loc, url=href, posted="",
                            id=f"gh:{b['slug']}:{jid}", text=""))
        if not new:
            break
    return out


def greenhouse(b, eu=False):
    if eu:
        return greenhouse_html(b, eu=True)
    r = requests.get(f"https://boards-api.greenhouse.io/v1/boards/{b['slug']}/jobs?content=true", headers=UA, timeout=TIMEOUT)
    if r.status_code == 404:
        return greenhouse_html(b)
    r.raise_for_status()
    j = r.json()
    out = []
    for p in j.get("jobs", []):
        out.append(dict(company=b["company"], title=p.get("title", ""),
                        location=(p.get("location") or {}).get("name", ""),
                        url=p.get("absolute_url", ""), posted=_date(p.get("first_published") or p.get("updated_at")),
                        id=f"gh:{b['slug']}:{p.get('id')}", text=_strip(html.unescape(p.get("content", "")))))
    return out


def lever(b):
    j = _get(f"https://api.lever.co/v0/postings/{b['slug']}?mode=json").json()
    return [dict(company=b["company"], title=p.get("text", ""),
                 location=(p.get("categories") or {}).get("location", ""), url=p.get("hostedUrl", ""),
                 posted=_date(p.get("createdAt")), id=f"lv:{b['slug']}:{p.get('id')}",
                 text=_strip(p.get("descriptionPlain", "") + " " + p.get("additionalPlain", "")))
            for p in j]


def ashby(b):
    j = _get(f"https://api.ashbyhq.com/posting-api/job-board/{b['slug']}?includeCompensation=false").json()
    return [dict(company=b["company"], title=p.get("title", ""), location=p.get("location", ""),
                 url=p.get("jobUrl", ""), posted=_date(p.get("publishedAt")),
                 id=f"ab:{b['slug']}:{p.get('id')}", text=_strip(p.get("descriptionPlain", "")))
            for p in j.get("jobs", [])]


def smartrecruiters(b):
    out, offset = [], 0
    while True:
        j = _get(f"https://api.smartrecruiters.com/v1/companies/{b['slug']}/postings?limit=100&offset={offset}").json()
        for p in j.get("content", []):
            loc = p.get("location") or {}
            out.append(dict(company=b["company"], title=p.get("name", ""),
                            location=", ".join(x for x in [loc.get("city"), loc.get("region"), loc.get("country")] if x),
                            url=f"https://jobs.smartrecruiters.com/{b['slug']}/{p.get('id')}",
                            posted=_date(p.get("releasedDate")), id=f"sr:{b['slug']}:{p.get('id')}", text=""))
        offset += 100
        if offset >= j.get("totalFound", 0) or offset > 1000:
            return out


WD_QUERIES = ["engineer", "intern"]


def workday(b):
    seen, out = set(), []
    for q in WD_QUERIES:
        for offset in range(0, 200, 20):
            j = _post(f"https://{b['host']}/wday/cxs/{b['tenant']}/{b['site']}/jobs",
                      {"appliedFacets": {}, "limit": 20, "offset": offset, "searchText": q}).json()
            posts = j.get("jobPostings", [])
            for p in posts:
                path = p.get("externalPath", "")
                if path in seen:
                    continue
                seen.add(path)
                out.append(dict(company=b["company"], title=p.get("title", ""), location=p.get("locationsText", ""),
                                url=f"https://{b['host']}/{b['site']}{path}", posted=_date(p.get("postedOn")),
                                id=f"wd:{b['tenant']}:{path.split('_')[-1]}", text=""))
            if len(posts) < 20 or offset >= 100:
                break
            time.sleep(2)
        time.sleep(3)
    return out


def eightfold(b):
    out, seen = [], set()
    for q in ["engineer", "new college grad", "intern"]:
        for start in range(0, 300, 50):
            url = f"https://{b['host']}/api/apply/v2/jobs?domain={b['domain']}&query={q}&location=United%20States&start={start}&num=50"
            r = requests.get(url, headers=UA, timeout=TIMEOUT)
            if r.status_code != 200 or "json" not in r.headers.get("content-type", ""):
                url = f"https://{b['host']}/api/pcsx/search?domain={b['domain']}&query={q}&location=United%20States&start={start}"
                r = _get(url)
            j = r.json()
            pos = j.get("positions") or (j.get("data") or {}).get("positions") or []
            for p in pos:
                pid = p.get("id")
                if pid in seen:
                    continue
                seen.add(pid)
                loc = p.get("location") or ", ".join(p.get("locations") or [])
                out.append(dict(company=b["company"], title=p.get("name", ""), location=loc,
                                url=p.get("canonicalPositionUrl") or f"https://{b['host']}/careers/job/{pid}",
                                posted=_date(p.get("t_create") or p.get("postedTs") or p.get("creationTs")),
                                id=f"ef:{b['domain']}:{pid}", text=_strip(p.get("job_description", ""))))
            if len(pos) < 50:
                break
            time.sleep(0.3)
    return out


def rmk(b):
    """SAP SuccessFactors Recruiting Marketing career sites (TSMC)."""
    out = []
    for start in range(0, 500, 25):
        r = _get(f"https://{b['host']}/search/?q={b.get('query', '')}&locationsearch={b.get('location', '')}"
                 f"&sortColumn=referencedate&sortDirection=desc&startrow={start}")
        rows = re.findall(r'<tr class="data-row">(.*?)</tr>', r.text, re.S)
        for row in rows:
            m = re.search(r'href="([^"]+)"[^>]*class="jobTitle-link"[^>]*>(.*?)</a>', row, re.S) or \
                re.search(r'class="jobTitle-link"[^>]*href="([^"]+)"[^>]*>(.*?)</a>', row, re.S)
            if not m:
                continue
            loc = re.search(r'class="jobLocation"[^>]*>(.*?)</span>', row, re.S)
            date = re.search(r'class="jobDate"[^>]*>(.*?)</span>', row, re.S)
            href = m.group(1)
            out.append(dict(company=b["company"], title=_strip(m.group(2)), location=_strip(loc.group(1) if loc else ""),
                            url=href if href.startswith("http") else f"https://{b['host']}{href}",
                            posted=_date(_strip(date.group(1)) if date else ""),
                            id=f"rmk:{href.rstrip('/').split('/')[-1]}", text=""))
        if len(rows) < 25:
            break
        time.sleep(0.5)
    return out


def rivian(b):
    out = []
    for page in range(1, 6):
        j = _get(f"https://{b['host']}/api/jobs?keywords=&limit=100&page={page}").json()
        jobs = j.get("jobs") or j.get("data") or []
        for item in jobs:
            p = item.get("data", item)
            loc = p.get("full_location") or p.get("location_name") or p.get("city", "")
            slug = p.get("slug") or p.get("req_id") or p.get("id")
            out.append(dict(company=b["company"], title=p.get("title", ""), location=loc,
                            url=f"https://{b['host']}/careers-home/jobs/{slug}",
                            posted=_date(p.get("posted_date") or p.get("create_date")),
                            id=f"rv:{slug}", text=_strip(p.get("description", ""))))
        if len(jobs) < 100:
            break
    return out


FETCHERS = {"greenhouse": greenhouse, "greenhouse_eu": lambda b: greenhouse(b, eu=True), "lever": lever,
            "ashby": ashby, "smartrecruiters": smartrecruiters, "workday": workday, "eightfold": eightfold,
            "rmk": rmk, "rivian": rivian}
