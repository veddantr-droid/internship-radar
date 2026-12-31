import csv
import json
import os
from .filters import other_platform_links

FIELDS = ["first_seen_utc", "score", "priority", "company", "title", "location", "region", "role_type", "cpt_fit_1to3",
          "term", "apply_link", "other_platforms", "source", "notes", "status", "posted_utc"]


def load_json(path, default):
    try:
        with open(path) as f:
            return json.load(f)
    except (FileNotFoundError, json.JSONDecodeError):
        return default


def save_json(path, obj):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w") as f:
        json.dump(obj, f, indent=1, sort_keys=True)


def read_rows(path):
    try:
        with open(path, newline="", encoding="utf-8") as f:
            return list(csv.DictReader(f))
    except FileNotFoundError:
        return []


def job_row(job, now_iso):
    from datetime import datetime, timedelta, timezone
    from .filters import posted_age_hours
    age = posted_age_hours(job.posted)
    posted_utc = (datetime.now(timezone.utc) - timedelta(hours=age)).isoformat(timespec="minutes") if age is not None else ""
    pri = {"automotive": "Automotive", "goee": "GOEE partner", "big": "Big brand"}.get(job.tier, "")
    return {"first_seen_utc": now_iso, "score": job.score, "priority": pri, "company": job.company, "title": job.title,
            "location": job.location, "region": job.region, "role_type": job.role_type, "cpt_fit_1to3": job.cpt_fit,
            "term": job.term_label, "apply_link": job.url, "other_platforms": other_platform_links(job),
            "source": job.source, "notes": job.notes.strip(), "status": "", "posted_utc": posted_utc}


def write_rows(path, new_rows, keep):
    """Newest first. Keeps any 'status' you typed into the CSV only if you edit the repo copy; the Google Sheet is the place for that."""
    rows = new_rows + read_rows(path)
    rows = rows[:keep]
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=FIELDS)
        w.writeheader()
        w.writerows(rows)


def write_live(path, live, max_age_hours=30):
    """All matched jobs whose company-site posting time is within max_age_hours, newest first.
    Keeps earlier rows that are still fresh, since slow feeds (Workday) are not read every run."""
    from datetime import datetime, timezone
    def age(r):
        try:
            return (datetime.now(timezone.utc) - datetime.fromisoformat(r["posted_utc"])).total_seconds() / 3600
        except (ValueError, KeyError, TypeError):
            return 1e9
    keyf = lambda r: (r.get("apply_link") or "").split("?")[0]
    rows = {keyf(r): r for r in read_rows(path) if age(r) <= max_age_hours}
    for r in live.values():
        k = keyf(r)
        if k in rows and rows[k].get("posted_utc", "") and rows[k]["posted_utc"] < r["posted_utc"]:
            r = dict(r, posted_utc=rows[k]["posted_utc"])   # "Posted Today" has no time: keep when we first saw it
        rows[k] = r
    out = sorted((r for r in rows.values() if age(r) <= max_age_hours), key=lambda r: r["posted_utc"], reverse=True)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=FIELDS, extrasaction="ignore")
        w.writeheader()
        w.writerows(out)
