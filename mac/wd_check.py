#!/usr/bin/env python3
"""Internship Radar, Mac part: checks Workday career sites (GM, Toyota, Nissan, NVIDIA, Boeing, banks...) from this Mac.
Workday blocks GitHub's servers, but answers a normal home connection. Runs every 15 minutes through launchd.
Uses only Python's standard library. Never applies to anything."""
import csv, json, os, re, subprocess, sys, time, urllib.error, urllib.parse, urllib.request
from datetime import datetime, timedelta, timezone

HOME = os.path.expanduser("~/.internship-radar")
LIST_URL = "https://raw.githubusercontent.com/veddantr-droid/internship-radar/main/mac/workday_list.json"
SEEN = os.path.join(HOME, "seen.json")
CSV = os.path.join(HOME, "workday_jobs.csv")
LOG = os.path.join(HOME, "log.txt")
UA = "Mozilla/5.0 (Macintosh) internship-radar-mac/1.0 (personal job search)"
INTERN = re.compile(r"\b(intern|interns|internship|co-?op|summer analyst|summer associate|trainee|early careers?)\b", re.I)
AZ = re.compile(r"(,\s*AZ\b)|\b(arizona|phoenix|tempe|chandler|scottsdale|mesa|gilbert|tucson)\b", re.I)


def log(msg):
    with open(LOG, "a") as f:
        f.write(f"{datetime.now():%Y-%m-%d %H:%M} {msg}\n")


def http(url, body=None):
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(url, data=data, headers={"User-Agent": UA, "Accept": "application/json",
                                                          "Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=25) as r:
        return json.loads(r.read().decode())


def slow_retry(fn, co):
    """When Workday says 'too many requests', wait as long as it asks (or 60 s) and try once more."""
    try:
        return fn(co)
    except urllib.error.HTTPError as e:
        if e.code != 429:
            raise
        wait = e.headers.get("Retry-After", "")
        time.sleep(min(int(wait), 120) if wait.isdigit() else 60)
        return fn(co)


def posted(text):
    t = (text or "").lower()
    d = 0 if "today" in t else 1 if "yesterday" in t else None
    if d is None:
        m = re.search(r"(\d+)\+?\s*day", t)
        d = int(m.group(1)) if m else None
    return "" if d is None else (datetime.now(timezone.utc) - timedelta(days=d)).date().isoformat()


def keep(title, rules):
    t = title.lower()
    if not INTERN.search(title):
        return False
    if not any(p in t for p in rules["prefer_terms"]) and any(p in t for p in rules["drop_terms"]):
        return False
    rx = lambda xs: [re.compile(x, re.I) for x in xs]
    if not any(p.search(title) for p in rx(rules["role_patterns"])):
        return False
    if any(p.search(title) for p in rx(rules["hard_exclude"])):
        return False
    if any(p.search(title) for p in rx(rules["exclude_title"])) and not any(p.search(title) for p in rx(rules["strong_override"])):
        return False
    return True


def check(co):
    t, wd, site = co["tenant"], co["wd"], co["site"]
    if co.get("host") == "myworkdaysite":
        base = f"https://{wd}.myworkdaysite.com"; link = f"{base}/recruiting/{t}/{site}"
    else:
        base = f"https://{t}.{wd}.myworkdayjobs.com"; link = f"{base}/en-US/{site}"
    d = http(f"{base}/wday/cxs/{t}/{site}/jobs", {"appliedFacets": {}, "limit": 20, "offset": 0, "searchText": "intern"})
    return [(co["name"], p.get("title", ""), p.get("locationsText", ""), link + p.get("externalPath", ""),
             p.get("postedOn", "")) for p in d.get("jobPostings", [])]


def notify(rows, topic):
    for company, title, loc, url, when in rows[:5]:
        msg = f"{title}\n{loc} · {when}"
        if topic:
            try:
                req = urllib.request.Request(f"https://ntfy.sh/{topic}", data=msg.encode(), headers={
                    "Title": f"New internship: {company}"[:120], "Click": url, "Tags": "briefcase", "Priority": "high"})
                urllib.request.urlopen(req, timeout=20)
            except Exception as e:
                log(f"push failed: {e}")
        subprocess.run(["osascript", "-e", f'display notification {json.dumps(msg)} with title {json.dumps("Internship: " + company)}'],
                       capture_output=True)
    if len(rows) > 5 and topic:
        try:
            urllib.request.urlopen(urllib.request.Request(f"https://ntfy.sh/{topic}", data=(
                f"{len(rows) - 5} more new Workday internships. Open ~/.internship-radar/workday_jobs.csv").encode(),
                headers={"Title": "More new internships"}), timeout=20)
        except Exception:
            pass


def main():
    os.makedirs(HOME, exist_ok=True)
    rules = http(LIST_URL)
    seen = json.load(open(SEEN)) if os.path.exists(SEEN) else {}
    first = not seen
    topic = open(os.path.join(HOME, "ntfy_topic")).read().strip() if os.path.exists(os.path.join(HOME, "ntfy_topic")) else ""
    fresh, ok, fail = [], 0, 0
    for co in rules["companies"]:
        try:
            jobs = slow_retry(check, co); ok += 1
        except Exception as e:
            fail += 1; log(f"{co['name']}: {type(e).__name__} {str(e)[:80]}")
            continue
        for row in jobs:
            company, title, loc, url, when = row
            key = f"{company}|{title}|{loc}".lower()
            if key in seen or not keep(title, rules):
                continue
            t = (when or "").lower()
            if not ("today" in t or "yesterday" in t):
                continue   # only jobs posted in the last day
            seen[key] = datetime.now().isoformat(timespec="minutes")
            fresh.append(row)
        time.sleep(6)   # one company every few seconds, well under Workday's limits
    # Arizona and posted-today first
    fresh.sort(key=lambda r: (not AZ.search(r[2] or ""), "today" not in (r[4] or "").lower()))
    new_file = not os.path.exists(CSV)
    with open(CSV, "a", newline="") as f:
        w = csv.writer(f)
        if new_file:
            w.writerow(["first_seen", "company", "title", "location", "posted", "apply_link"])
        for company, title, loc, url, when in fresh:
            w.writerow([datetime.now().strftime("%Y-%m-%d %H:%M"), company, title, loc, posted(when) or when, url])
    json.dump(seen, open(SEEN, "w"))
    send_to_sheet(fresh)
    if fresh and not first:
        notify(fresh, topic)
    log(f"checked {ok} sites ({fail} failed), {len(fresh)} new{' (first run: saved quietly)' if first else ''}")


def send_to_sheet(rows):
    """Send fresh Workday jobs to the tracker's Today tab (Apps Script web app URL in ~/.internship-radar/sheet_url)."""
    path = os.path.join(HOME, "sheet_url")
    if not rows or not os.path.exists(path):
        return
    url = open(path).read().strip()
    now = datetime.now(timezone.utc)
    jobs = []
    for company, title, loc, link, when in rows:
        t = (when or "").lower()
        ts = now if "today" in t else now - timedelta(hours=24)
        jobs.append({"company": company, "title": title, "location": loc, "apply_link": link,
                     "posted_utc": ts.isoformat(timespec="minutes")})
    try:
        req = urllib.request.Request(url, data=json.dumps({"jobs": jobs}).encode(),
                                     headers={"Content-Type": "application/json"})
        urllib.request.urlopen(req, timeout=30).read()
        log(f"sent {len(jobs)} jobs to the sheet")
    except Exception as e:
        log(f"sheet send failed: {type(e).__name__} {str(e)[:80]}")


if __name__ == "__main__":
    try:
        main()
    except Exception as e:
        log(f"run failed: {type(e).__name__}: {e}")
        sys.exit(1)
