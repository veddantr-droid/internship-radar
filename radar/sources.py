"""Job sources. Each fetcher returns a list[Job] and raises on failure; main.py records failures in the health report."""
import os
import time
from datetime import datetime, timezone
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


def workday(co):
    host = f"https://{co['tenant']}.{co['wd']}.myworkdayjobs.com"
    api = f"{host}/wday/cxs/{co['tenant']}/{co['site']}/jobs"
    out, offset = [], 0
    while offset < 100:
        for attempt in range(4):
            r = requests.post(api, headers={**UA, "Content-Type": "application/json", "Accept": "application/json"}, timeout=TIMEOUT,
                              json={"appliedFacets": {}, "limit": 20, "offset": offset, "searchText": "intern"})
            if r.status_code == 429:
                time.sleep(4 * (attempt + 1))
                continue
            break
        r.raise_for_status()
        time.sleep(1.2)
        posts = r.json().get("jobPostings", [])
        if not posts:
            break
        for p in posts:
            ext = p.get("externalPath", "")
            ident = (p.get("bulletFields") or [ext])[0]
            out.append(Job("workday", str(ident), co["name"], p.get("title", ""), p.get("locationsText", ""),
                           f"{host}/en-US/{co['site']}{ext}", p.get("postedOn", "")))
        offset += 20
    return out


ATS = {"greenhouse": greenhouse, "lever": lever, "ashby": ashby, "smartrecruiters": smartrecruiters, "workday": workday}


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
