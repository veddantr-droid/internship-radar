"""Job sources. Each fetcher returns a list[Job] and raises on failure; main.py records failures in the health report."""
import os
import re
import time
from datetime import datetime, timedelta, timezone
import requests

from .models import Job

UA = {"User-Agent": "internship-radar/1.0 (personal job search)"}
TIMEOUT = 25


def _get(url, **kw):
    last = None
    for i in range(3):
        try:
            r = requests.get(url, headers=UA, timeout=TIMEOUT, **kw)
            if r.status_code == 429:
                time.sleep(2 * (i + 1))
                continue
            r.raise_for_status()
            return r
        except requests.RequestException as e:
            last = e
            time.sleep(1 + i)
    raise last


def _iso_ms(ms):
    try:
        return datetime.fromtimestamp(int(ms) / 1000, tz=timezone.utc).isoformat()
    except Exception:
        return ""


# ---------- company career-page feeds (public JSON used by the career sites) ----------
def greenhouse(co):
    d = _get(f"https://boards-api.greenhouse.io/v1/boards/{co['slug']}/jobs").json()
    return [Job("greenhouse", str(j["id"]), co["name"], j.get("title", ""), (j.get("location") or {}).get("name", ""),
                j.get("absolute_url", ""), j.get("updated_at", "")) for j in d.get("jobs", [])]


def lever(co):
    d = _get(f"https://api.lever.co/v0/postings/{co['slug']}", params={"mode": "json"}).json()
    out = []
    for j in d:
        cat = j.get("categories") or {}
        out.append(Job("lever", j["id"], co["name"], j.get("text", ""), cat.get("location", "") or "",
                       j.get("hostedUrl", ""), _iso_ms(j.get("createdAt")), j.get("descriptionPlain", "") or ""))
    return out


def ashby(co):
    d = _get(f"https://api.ashbyhq.com/posting-api/job-board/{co['slug']}").json()
    return [Job("ashby", j["id"], co["name"], j.get("title", ""), j.get("location", "") or "",
                j.get("jobUrl", ""), j.get("publishedAt", "") or "", j.get("descriptionPlain", "") or "")
            for j in d.get("jobs", []) if j.get("isListed", True)]


def smartrecruiters(co):
    d = _get(f"https://api.smartrecruiters.com/v1/companies/{co['slug']}/postings", params={"q": "intern", "limit": 100}).json()
    out = []
    for j in d.get("content", []):
        loc = j.get("location") or {}
        place = ", ".join(x for x in [loc.get("city"), loc.get("region"), (loc.get("country") or "").upper()] if x)
        out.append(Job("smartrecruiters", j["id"], co["name"], j.get("name", ""), place,
                       f"https://jobs.smartrecruiters.com/{co['slug']}/{j['id']}", j.get("releasedDate", "")))
    return out


def _wd_posted(text):
    """Workday says 'Posted Today', 'Posted Yesterday', 'Posted 3 Days Ago', 'Posted 30+ Days Ago'."""
    t = (text or "").lower()
    days = 0 if "today" in t else 1 if "yesterday" in t else None
    if days is None:
        m = re.search(r"(\d+)\+?\s*day", t)
        days = int(m.group(1)) if m else None
    if days is None:
        return text or ""
    return (datetime.now(timezone.utc) - timedelta(days=days)).date().isoformat()


def _post_json(url, body, tries=4):
    for attempt in range(tries):
        r = requests.post(url, headers={**UA, "Content-Type": "application/json", "Accept": "application/json"},
                          timeout=TIMEOUT, json=body)
        if r.status_code in (429, 503):
            wait = r.headers.get("Retry-After", "")
            time.sleep(min(int(wait), 30) if wait.isdigit() else 5 * (attempt + 1))
            continue
        r.raise_for_status()
        return r.json()
    r.raise_for_status()


def workday(co):
    """Workday career sites. Two address styles: tenant.wdN.myworkdayjobs.com and wdN.myworkdaysite.com/recruiting/tenant."""
    t, wd, site = co["tenant"], co["wd"], co["site"]
    if co.get("host") == "myworkdaysite":
        base = f"https://{wd}.myworkdaysite.com"
        link = f"{base}/recruiting/{t}/{site}"
    else:
        base = f"https://{t}.{wd}.myworkdayjobs.com"
        link = f"{base}/en-US/{site}"
    api = f"{base}/wday/cxs/{t}/{site}/jobs"
    out, offset = [], 0
    while offset < 60:
        posts = _post_json(api, {"appliedFacets": {}, "limit": 20, "offset": offset, "searchText": co.get("search", "intern")})
        posts = (posts or {}).get("jobPostings", [])
        for p in posts:
            ext = p.get("externalPath", "")
            ident = (p.get("bulletFields") or [ext])[0]
            out.append(Job("workday", str(ident), co["name"], p.get("title", ""), p.get("locationsText", ""),
                           f"{link}{ext}", _wd_posted(p.get("postedOn", ""))))
        # only read further pages while the results are still fresh (posted in the last 2 days)
        if len(posts) < 20 or not all(("today" in (p.get("postedOn") or "").lower() or "yesterday" in (p.get("postedOn") or "").lower()) for p in posts):
            break
        offset += 20
        time.sleep(1.5)
    return out


def oracle(co):
    """Oracle Recruiting Cloud (Ford, Texas Instruments, American Express, Goldman Sachs, JPMorgan...). Newest first."""
    host, site = co["host"], co["site"]
    url = (f"https://{host}/hcmRestApi/resources/latest/recruitingCEJobRequisitions?onlyData=true"
           f"&expand=requisitionList.secondaryLocations&finder=findReqs;siteNumber={site},facetsList=LOCATIONS,"
           f"limit=50,keyword=%22{co.get('search', 'intern')}%22,sortBy=POSTING_DATES_DESC")
    d = _get(url, headers={**UA, "Accept": "application/json"}).json()
    items = (d.get("items") or [{}])[0].get("requisitionList", []) if d.get("items") else []
    return [Job("oracle", str(j.get("Id")), co["name"], j.get("Title", ""), j.get("PrimaryLocation", "") or "",
                f"https://{host}/hcmUI/CandidateExperience/en/sites/{site}/job/{j.get('Id')}", j.get("PostedDate", "") or "",
                j.get("ShortDescriptionStr", "") or "") for j in items]


def eightfold(co):
    """Eightfold career sites (Microsoft, John Deere, Qualcomm, Lam Research, Infineon, Starbucks, Netflix)."""
    host, dom = co["host"], co["domain"]
    q = co.get("search", "intern")
    try:
        d = _get(f"https://{host}/api/apply/v2/jobs", params={"domain": dom, "query": q, "num": 50, "start": 0,
                                                             "sort_by": "timestamp"}).json()
        pos = d.get("positions", [])
        return [Job("eightfold", str(p.get("id")), co["name"], p.get("name", ""), p.get("location", "") or "",
                    p.get("canonicalPositionUrl") or f"https://{host}/careers/job/{p.get('id')}",
                    _iso_ms((p.get("t_create") or 0) * 1000)) for p in pos]
    except requests.RequestException:
        d = _get(f"https://{host}/api/pcsx/search", params={"domain": dom, "query": q, "start": 0,
                                                           "sort_by": "timestamp"}).json()
        pos = (d.get("data") or {}).get("positions", [])
        return [Job("eightfold", str(p.get("id")), co["name"], p.get("name", ""), ", ".join(p.get("locations") or []),
                    f"https://{host}" + (p.get("positionUrl") or f"/careers/job/{p.get('id')}"),
                    _iso_ms((p.get("postedTs") or 0) * 1000)) for p in pos]


def amazon(co):
    d = _get("https://www.amazon.jobs/en/search.json", params={"base_query": co.get("search", "intern"), "result_limit": 100,
                                                              "sort": "recent", "country": "USA"}).json()
    return [Job("amazon", str(j.get("id_icims") or j.get("id")), co["name"], j.get("title", ""),
                j.get("normalized_location") or j.get("location", ""), "https://www.amazon.jobs" + j.get("job_path", ""),
                j.get("posted_date", ""), j.get("basic_qualifications", "") or "") for j in d.get("jobs", [])]


def successfactors(co):
    """SAP SuccessFactors career sites (BMW Group, Hyundai, Lam Research...) publish an RSS feed of open jobs."""
    import xml.etree.ElementTree as ET
    host = co["host"]
    r = _get(f"https://{host}/services/rss/job/", params={"locale": "en_US", "keywords": co.get("search", "intern")})
    root = ET.fromstring(r.content)
    out = []
    for it in root.iter("item"):
        title = (it.findtext("title") or "").strip()
        link = (it.findtext("link") or "").strip()
        loc = ""
        m = re.search(r"\(([^()]*)\)\s*$", title)
        if m:
            loc, title = m.group(1), title[:m.start()].strip()
        out.append(Job("successfactors", link.rstrip("/").split("/")[-1] or link, co["name"], title, loc, link,
                       it.findtext("pubDate") or "", re.sub(r"<[^>]+>", " ", it.findtext("description") or "")))
    return out


ATS = {"greenhouse": greenhouse, "lever": lever, "ashby": ashby, "smartrecruiters": smartrecruiters, "workday": workday,
       "oracle": oracle, "eightfold": eightfold, "amazon": amazon, "successfactors": successfactors}


# ---------- aggregators ----------
def adzuna(cfg):
    app_id, app_key = os.environ.get("ADZUNA_APP_ID"), os.environ.get("ADZUNA_APP_KEY")
    if not (app_id and app_key):
        raise RuntimeError("ADZUNA_APP_ID / ADZUNA_APP_KEY not set (free key at developer.adzuna.com)")
    out = []
    for country in cfg["adzuna_countries"]:
        for q in cfg["adzuna_queries"]:
            d = _get(f"https://api.adzuna.com/v1/api/jobs/{country}/search/1",
                     params={"app_id": app_id, "app_key": app_key, "what": q, "results_per_page": 50,
                             "sort_by": "date", "max_days_old": cfg["adzuna_max_days_old"],
                             "content-type": "application/json"}).json()
            for j in d.get("results", []):
                out.append(Job("adzuna-" + country, str(j["id"]), (j.get("company") or {}).get("display_name", ""),
                               j.get("title", ""), (j.get("location") or {}).get("display_name", "") + (", USA" if country == "us" else ""),
                               j.get("redirect_url", ""), j.get("created", ""), j.get("description", "") or ""))
    # Company-name queries for automotive and partner brands: US only, a rotating slice per run to stay inside the free quota
    names = cfg.get("adzuna_company_names") or []
    if names:
        per = 8
        hour = int(time.time() // 3600)
        start = (hour * per) % max(len(names), 1)
        batch = (names + names)[start:start + per]
        for nm in batch:
            try:
                d = _get("https://api.adzuna.com/v1/api/jobs/us/search/1",
                         params={"app_id": app_id, "app_key": app_key, "what": "intern", "company": nm, "results_per_page": 30,
                                 "sort_by": "date", "max_days_old": 14, "content-type": "application/json"}).json()
            except Exception:
                continue
            for j in d.get("results", []):
                out.append(Job("adzuna-us", str(j["id"]), (j.get("company") or {}).get("display_name", ""),
                               j.get("title", ""), (j.get("location") or {}).get("display_name", "") + ", USA",
                               j.get("redirect_url", ""), j.get("created", ""), j.get("description", "") or ""))
    return out


def muse(cfg):
    out = []
    for cat in cfg["muse_categories"]:
        try:
            d = _get("https://www.themuse.com/api/public/jobs",
                     params={"category": cat, "level": "Internship", "page": 1, "descending": "true"}).json()
        except Exception:
            continue  # a category name the API does not know should not sink the whole source
        for j in d.get("results", []):
            locs = ", ".join(l.get("name", "") for l in j.get("locations", []))
            out.append(Job("muse", str(j["id"]), (j.get("company") or {}).get("name", ""), j.get("name", ""), locs,
                           (j.get("refs") or {}).get("landing_page", ""), j.get("publication_date", ""),
                           j.get("contents", "") or ""))
    return out


SIMPLIFY_URLS = ["https://raw.githubusercontent.com/SimplifyJobs/Summer2027-Internships/dev/.github/scripts/listings.json"]


def simplify(cfg):
    d, err = [], None
    for u in SIMPLIFY_URLS:
        try:
            d += _get(u).json()
        except Exception as e:  # keep going; health report shows it
            err = e
    if not d and err:
        raise err
    out = []
    for x in d:
        if not (x.get("active") and x.get("is_visible", True)):
            continue
        j = Job("simplify", x["id"], x.get("company_name", ""), x.get("title", ""),
                ", ".join(x.get("locations") or []), x.get("url", ""),
                datetime.fromtimestamp(x.get("date_posted", 0), tz=timezone.utc).isoformat(),
                terms=[t for t in x.get("terms", []) if t != "N/A"])
        if x.get("sponsorship") in ("Does Not Offer Sponsorship", "U.S. Citizenship is Required"):
            j.description = "no sponsorship" if x["sponsorship"].startswith("Does") else "U.S. citizenship required"
        out.append(j)
    return out
