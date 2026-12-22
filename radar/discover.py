"""Self-discovering job feeds.

Each run tests a batch of brands from brands.yaml against the public job-board feeds
(Greenhouse, Lever, Ashby), remembers which ones work in data/boards.json, and fetches
jobs from the working ones in rotation. Brands that never answer are retried monthly.
"""
import re
import time
from concurrent.futures import ThreadPoolExecutor

import requests

from . import sources

UA = {"User-Agent": "internship-radar/1.0 (personal job search)"}
PROBE_TIMEOUT = 8
PROBE_PER_RUN = 45          # brands tested per run
FETCH_PER_RUN = 40          # working boards fetched per run
FETCH_EVERY_MIN = 60        # each working board is re-read about hourly
RETRY_FAILED_DAYS = 30
RECHECK_OK_DAYS = 14


def norm(s):
    return re.sub(r"[^a-z0-9]+", " ", (s or "").lower()).strip()


def load_brands(data):
    """brands.yaml -> list of {name, tier, slugs}."""
    out, seen = [], set()
    for tier in ("automotive", "big"):
        for entry in data.get(tier) or []:
            parts = [p.strip() for p in str(entry).split("|") if p.strip()]
            name = parts[0]
            if norm(name) in seen:
                continue
            seen.add(norm(name))
            auto = re.sub(r"[^a-z0-9]+", "", name.lower())
            slugs = []
            for s in parts[1:] + [auto, re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")]:
                if s and s not in slugs:
                    slugs.append(s)
            out.append({"name": name, "tier": tier, "slugs": slugs[:4]})
    return out


def _name_ok(board_name, brand):
    """Greenhouse returns the board's company name: it must share a real word with the brand."""
    a = set(w for w in norm(board_name).split() if len(w) > 2)
    b = set(w for w in norm(brand).split() if len(w) > 2)
    return bool(a & b) or norm(board_name).replace(" ", "") == norm(brand).replace(" ", "")


def probe(brand):
    """Return {'ats':..., 'slug':...} for the first feed that works, or None."""
    for slug in brand["slugs"]:
        try:
            r = requests.get(f"https://boards-api.greenhouse.io/v1/boards/{slug}", headers=UA, timeout=PROBE_TIMEOUT)
            if r.status_code == 200 and _name_ok(r.json().get("name", ""), brand["name"]):
                return {"ats": "greenhouse", "slug": slug}
        except Exception:
            pass
        # Lever and Ashby do not return a company name, so only trust an exact, long-enough slug
        exact = re.sub(r"[^a-z0-9]+", "", brand["name"].lower())
        if slug != exact or len(slug) < 4:
            continue
        try:
            r = requests.get(f"https://api.lever.co/v0/postings/{slug}", params={"mode": "json", "limit": 1},
                             headers=UA, timeout=PROBE_TIMEOUT)
            if r.status_code == 200 and isinstance(r.json(), list) and r.json():
                return {"ats": "lever", "slug": slug}
        except Exception:
            pass
        try:
            r = requests.get(f"https://api.ashbyhq.com/posting-api/job-board/{slug}", headers=UA, timeout=PROBE_TIMEOUT)
            if r.status_code == 200 and (r.json().get("jobs") or []):
                return {"ats": "ashby", "slug": slug}
        except Exception:
            pass
    return None


def _due_for_probe(rec, now):
    if rec is None:
        return True
    age_days = (now - rec.get("checked", 0)) / 86400
    return age_days >= (RECHECK_OK_DAYS if rec.get("ok") else RETRY_FAILED_DAYS)


def run(brands, boards, now=None, known_slugs=()):
    """Probe a batch, then fetch a batch of working boards. Mutates `boards`; returns (jobs, summary)."""
    now = now or time.time()
    known = set(known_slugs)
    todo = [b for b in brands if _due_for_probe(boards.get(b["name"]), now)][:PROBE_PER_RUN]
    with ThreadPoolExecutor(max_workers=12) as ex:
        for b, hit in zip(todo, ex.map(probe, todo)):
            prev = boards.get(b["name"], {})
            if hit and hit["slug"] not in known:
                boards[b["name"]] = {**prev, **hit, "tier": b["tier"], "ok": True, "checked": now}
            else:
                boards[b["name"]] = {**prev, "tier": b["tier"], "ok": False, "checked": now}

    working = [(n, r) for n, r in boards.items() if r.get("ok")]
    working.sort(key=lambda nr: nr[1].get("fetched", 0))
    batch = [(n, r) for n, r in working
             if "fetched" not in r or now - r["fetched"] >= FETCH_EVERY_MIN * 60 - 30][:FETCH_PER_RUN]

    def fetch(nr):
        name, rec = nr
        try:
            return name, sources.ATS[rec["ats"]]({"name": name, "slug": rec["slug"]}), None
        except Exception as e:  # noqa
            return name, [], str(e)[:120]

    jobs, errors = [], 0
    with ThreadPoolExecutor(max_workers=8) as ex:
        for name, res, err in ex.map(fetch, batch):
            boards[name]["fetched"] = now
            if err:
                errors += 1
                boards[name]["last_error"] = err
            else:
                boards[name].pop("last_error", None)
                boards[name]["jobs"] = len(res)
            jobs.extend(res)
    summary = (f"probed {len(todo)} brands, {len(working)} working feeds known "
               f"({sum(1 for _, r in working if r.get('tier') == 'automotive')} automotive), "
               f"read {len(batch)} this run, {errors} errors")
    return jobs, summary
