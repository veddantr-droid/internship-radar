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
