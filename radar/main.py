"""Internship Radar: run every ~10 minutes (GitHub Actions). New matching internships -> CSV + push + email."""
import argparse
import os
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone

import yaml

from . import discover, notify, sources, store
from .filters import Evaluator

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
P = lambda *a: os.path.join(ROOT, *a)


def load_yaml(path):
    with open(path) as f:
        return yaml.safe_load(f)


def build_tiers(companies, brands=()):
    tiers = {}
    import re
    for b in brands:   # famous brands first, so companies.yaml (GOEE partners etc.) wins on overlap
        tiers[re.sub(r"[^a-z0-9]+", " ", b["name"].lower()).strip()] = b["tier"]
    for c in companies:
        for a in [c["name"]] + c.get("aliases", []):
            tiers[re.sub(r"[^a-z0-9]+", " ", a.lower()).strip()] = c["tier"]
    return tiers


def due(state, group, minutes, now):
    last = state.get("last_run", {}).get(group, 0)
    return now - last >= minutes * 60 - 30   # small tolerance for GitHub's scheduling jitter


def collect(cfg, companies, state, now, health, only=None, brands=(), boards=None):
    jobs = []
    tasks = []
    if only in (None, "discover") and brands and boards is not None:
        known = [c.get("slug") for c in companies if c.get("slug")]
        def disc():
            res, summary = discover.run(brands, boards, now, known)
            health["discover_summary"] = {"ok": True, "jobs": len(res), "error": None, "note": summary}
            return res
        tasks.append(("discover", disc))
    wd_queue = []
    if (only in (None, "ats")) and due(state, "ats", cfg["cadence_minutes"]["ats"], now):
        for c in companies:
            fn = sources.ATS.get(c.get("ats"))
            if not fn:
                continue
            if c["ats"] == "workday":
                wd_queue.append(c)   # Workday rate-limits shared IPs: read these one at a time, below
            else:
                tasks.append((f"ats:{c['name']}", lambda c=c, fn=fn: fn(c)))
        state.setdefault("last_run", {})["ats"] = now
    for group, fn in (("muse", sources.muse), ("adzuna", sources.adzuna), ("simplify", sources.simplify)):
        if only in (None, group) and due(state, group, cfg["cadence_minutes"][group], now):
            tasks.append((group, lambda fn=fn: fn(cfg)))
            state.setdefault("last_run", {})[group] = now

    def run(t):
        name, fn = t
        try:
            res = fn()
            return name, res, None
        except Exception as e:  # noqa
            return name, [], f"{type(e).__name__}: {str(e)[:160]}"

    def workday_lane():
        """Oldest-checked first, one request at a time, within a time budget; the rest wait for the next run."""
        seen_at = state.setdefault("workday_last", {})
        order = sorted(wd_queue, key=lambda c: (seen_at.get(c["name"], 0), c.get("tier") not in ("automotive", "goee", "big")))
        budget = time.time() + cfg.get("workday_budget_seconds", 240)
        results, blocked = [], 0
        for c in order:
            if time.time() > budget:
                break
            name, res, err = run((f"ats:{c['name']}", lambda c=c: sources.workday(c)))
            if err is None or "429" not in err:
                seen_at[c["name"]] = now
                blocked = 0
            else:
                blocked += 1
            results.append((name, res, err))
            if blocked >= 3:   # Workday is refusing this machine's address: stop, try again next run
                break
            time.sleep(cfg.get("workday_gap_seconds", 2))
        return results

    with ThreadPoolExecutor(max_workers=8) as ex:
        lane = ex.submit(workday_lane) if wd_queue else None
        for name, res, err in ex.map(run, tasks):
            health[name] = {"ok": err is None, "jobs": len(res), "error": err, "at": datetime.now(timezone.utc).isoformat()}
            jobs.extend(res)
        for name, res, err in (lane.result() if lane else []):
            health[name] = {"ok": err is None, "jobs": len(res), "error": err, "at": datetime.now(timezone.utc).isoformat()}
            jobs.extend(res)
    return jobs


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--no-alerts", action="store_true", help="record jobs but send nothing")
    ap.add_argument("--only", choices=["ats", "muse", "adzuna", "simplify", "discover"])
    args = ap.parse_args(argv)

    cfg, companies = load_yaml(P("config.yaml")), load_yaml(P("companies.yaml"))
    brands = discover.load_brands(load_yaml(P("brands.yaml"))) if os.path.exists(P("brands.yaml")) else []
    boards = store.load_json(P("data", "boards.json"), {})
    ev = Evaluator(cfg, build_tiers(companies, brands))
    seen = store.load_json(P("data", "seen.json"), {})
    state = store.load_json(P("data", "state.json"), {})
    health = store.load_json(P("data", "health.json"), {})
    now = time.time()
    first_run = not seen

    known_feeds = set(state.get("known_feeds", []))
    raw = collect(cfg, companies, state, now, health, args.only, brands, boards)
    # a company feed read for the first time lists everything already open: save it quietly, alert only on later posts
    from_feeds = {j.company for j in raw if j.source in sources.ATS}
    quiet = from_feeds - known_feeds if known_feeds or seen else set()
    state["known_feeds"] = sorted(known_feeds | from_feeds)
    now_iso = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M")
    fresh_rows, batch_keys, live = [], set(), {}
    for j in raw:
        if not j.url or not j.company:
            continue
        if not ev.evaluate(j):
            continue
        row = store.job_row(j, now_iso)
        if row["posted_utc"]:
            live[j.key] = row   # every open match posted in the last day, seen before or not
        if j.key in seen or j.key in batch_keys:
            continue
        batch_keys.add(j.key)
        seen[j.key] = now_iso
        fresh_rows.append(store.job_row(j, now_iso))

    fresh_rows.sort(key=lambda r: -int(r["score"]))
    if fresh_rows:
        store.write_rows(P("data", "jobs.csv"), fresh_rows, cfg["keep_rows"])
    store.write_live(P("data", "live.csv"), live, cfg.get("max_age_hours", 30))
    store.save_json(P("data", "seen.json"), seen)
    store.save_json(P("data", "state.json"), state)
    store.save_json(P("data", "health.json"), health)
    store.save_json(P("data", "boards.json"), boards)

    alertable = [r for r in fresh_rows if int(r["score"]) >= cfg["alert_threshold"] and r["company"] not in quiet]
    log = [f"fetched {len(raw)} postings, {len(fresh_rows)} new matches, {len(alertable)} above alert threshold"]
    failing = {k: v["error"] for k, v in health.items() if not v["ok"]}
    if failing:
        log.append(f"{len(failing)} sources failing (see data/health.json)")
    if args.no_alerts or first_run:
        log.append("first run or --no-alerts: sheet filled, no alerts sent" if first_run else "alerts disabled")
        if first_run and os.environ.get("NTFY_TOPIC") and not args.no_alerts:
            try:
                import requests
                requests.post(f"https://ntfy.sh/{os.environ['NTFY_TOPIC']}", timeout=20,
                              data=f"Radar is live. {len(fresh_rows)} open internships already on your sheet.".encode(),
                              headers={"Title": "Internship Radar started"})
            except Exception as e:  # noqa
                log.append(f"start push failed: {e}")
    elif alertable:
        cap = cfg["max_push_per_run"]
        for fn, rows in ((notify.push, alertable[:cap]), (notify.email, alertable)):
            try:
                log.append(fn(rows, len(alertable) - cap) if fn is notify.push and len(alertable) > cap else fn(rows))
            except Exception as e:  # noqa
                log.append(f"{fn.__name__} failed: {type(e).__name__}: {e}")
    print("\n".join(log))
    return 0


if __name__ == "__main__":
    sys.exit(main())
