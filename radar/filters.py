"""Decides whether a posting is a relevant internship and how well it fits."""
import re
from datetime import datetime, timezone
from urllib.parse import quote_plus

INTERN_RE = re.compile(
    r"\b(intern|interns|internship|internships|co-?op|coop|apprentice|trainee|working student|"
    r"summer analyst|summer associate|student worker|early careers?)\b", re.I)

US_STATES = ("AL AK AZ AR CA CO CT DE FL GA HI ID IL IN IA KS KY LA ME MD MA MI MN MS MO MT NE NV NH NJ NM NY NC ND "
             "OH OK OR PA RI SC SD TN TX UT VT VA WA WV WI WY DC").split()
US_STATE_RE = re.compile(r"(,\s*(" + "|".join(US_STATES) + r")\b)|\b(united states|usa|u\.s\.a?\.?)\b", re.I)
ASIA_RE = re.compile(r"\b(singapore|japan|tokyo|osaka|hong kong|india|bangalore|bengaluru|mumbai|delhi|gurgaon|gurugram|"
                     r"hyderabad|pune|chennai|korea|seoul|china|shanghai|beijing|taiwan|taipei|thailand|bangkok|malaysia|"
                     r"kuala lumpur|vietnam|indonesia|jakarta|philippines|manila|dubai|uae|abu dhabi|saudi|qatar|israel)\b", re.I)
EUROPE_RE = re.compile(r"\b(united kingdom|uk|london|manchester|ireland|dublin|germany|munich|berlin|frankfurt|stuttgart|"
                       r"hamburg|netherlands|amsterdam|eindhoven|rotterdam|switzerland|zurich|geneva|france|paris|spain|"
                       r"madrid|barcelona|italy|milan|rome|sweden|stockholm|gothenburg|denmark|copenhagen|norway|oslo|"
                       r"finland|helsinki|belgium|brussels|austria|vienna|poland|warsaw|portugal|lisbon|czech|prague|"
                       r"europe|emea)\b", re.I)
OTHER_RE = re.compile(r"\b(canada|toronto|vancouver|mexico|brazil|australia|sydney|melbourne|south africa|nigeria|egypt|"
                      r"argentina|chile|colombia)\b", re.I)


def posted_age_hours(posted):
    """Hours since a job was posted, or None when the source gave no usable date."""
    t = (posted or "").strip()
    if not t:
        return None
    now = datetime.now(timezone.utc)
    low = t.lower()
    if "today" in low or "just posted" in low:
        return 0.0
    if "yesterday" in low:
        return 24.0
    m = re.search(r"(\d+)\+?\s*(hour|day|week|month)", low)
    if m:
        n = int(m.group(1)); unit = m.group(2)
        return n * {"hour": 1, "day": 24, "week": 168, "month": 720}[unit]
    if re.fullmatch(r"\d{10,13}", t):
        ts = int(t) / (1000 if len(t) == 13 else 1)
        return (now - datetime.fromtimestamp(ts, tz=timezone.utc)).total_seconds() / 3600
    for fmt in ("%Y-%m-%dT%H:%M:%S.%f%z", "%Y-%m-%dT%H:%M:%S%z", "%Y-%m-%dT%H:%M:%S.%fZ", "%Y-%m-%dT%H:%M:%SZ",
                "%Y-%m-%dT%H:%M:%S", "%Y-%m-%d", "%B %d, %Y", "%b %d, %Y", "%d %B %Y", "%m/%d/%Y",
                "%a, %d %b %Y %H:%M:%S %Z", "%a, %d %b %Y %H:%M:%S %z"):
        try:
            d = datetime.strptime(t.replace("Z", "+0000") if "%z" in fmt and t.endswith("Z") else t, fmt)
        except ValueError:
            continue
        if d.tzinfo is None:
            d = d.replace(tzinfo=timezone.utc)
        if "%H" not in fmt:   # a date with no time: count from the end of that day
            d = d.replace(hour=23, minute=59)
        return max(0.0, (now - d).total_seconds() / 3600)
    return None


def effective_max_age(cfg):
    """max_age_hours, or a temporary wider window until a set date (e.g. 96h for one day)."""
    base = float(cfg.get("max_age_hours", 30))
    tmp = cfg.get("temp_max_age") or {}
    try:
        if tmp and datetime.now(timezone.utc) < datetime.fromisoformat(str(tmp["until_utc"])):
            return float(tmp["hours"])
    except (KeyError, ValueError, TypeError):
        pass
    return base


AZ_RE = re.compile(r"(,\s*AZ\b)|\b(arizona|phoenix|tempe|chandler|scottsdale|mesa|gilbert|tucson|glendale, az)\b", re.I)


def detect_region(location: str) -> str:
    loc = location or ""
    if not loc.strip():
        return "unknown"
    if US_STATE_RE.search(loc):
        return "us"
    if ASIA_RE.search(loc):
        return "asia"
    if EUROPE_RE.search(loc):
        return "europe"
    if OTHER_RE.search(loc):
        return "other"
    if re.search(r"\bremote\b", loc, re.I):
        return "unknown"
    return "unknown"


class Evaluator:
    def __init__(self, cfg: dict, tiers: dict):
        self.cfg = cfg
        self.tiers = tiers  # {normalized alias: tier}
        # whole-word matching, longest alias first (so 'ducati' can never match inside 'education')
        self._alias_res = [(re.compile(r'(?<![a-z0-9])' + re.escape(a) + r'(?![a-z0-9])'), t)
                           for a, t in sorted(tiers.items(), key=lambda kv: -len(kv[0])) if a]
        c = lambda xs: [re.compile(x, re.I) for x in xs]
        self.groups = [(name, g["cpt_fit"], c(g["patterns"])) for name, g in cfg["role_groups"].items()]
        self.interest = {name: g.get("interest_bonus", 0) for name, g in cfg["role_groups"].items()}
        self.hard = c(cfg.get("hard_exclude", []))
        self.skip_companies = c(cfg.get("exclude_companies", []))
        self.max_age_hours = effective_max_age(cfg)
        self.exclude = c(cfg["exclude_title"])
        self.strong = c(cfg["strong_override"])
        self.drop_desc = c(cfg["drop_description"])
        self.flag_desc = c(cfg["flag_description"])
        self.drop_terms = [t.lower() for t in cfg["drop_terms"]]
        self.prefer_terms = [t.lower() for t in cfg["prefer_terms"]]
        self.regions = cfg["regions"]
        self.include_regions = set(cfg["include_regions"])

    # -- helpers
    def tier_of(self, company: str) -> str:
        n = re.sub(r"[^a-z0-9]+", " ", (company or "").lower()).strip()
        if not n:
            return "other"
        for rx, tier in self._alias_res:
            if rx.search(n):
                return tier
        return "other"

    def evaluate(self, job):
        """Returns True if the job should be kept. Fills in the scoring fields."""
        title = job.title or ""
        blob_terms = " ".join(job.terms or []).lower()
        text = f"{title} {blob_terms}".lower()

        if not INTERN_RE.search(title) and not INTERN_RE.search(blob_terms):
            return False
        if any(p.search(job.company or "") for p in self.skip_companies):
            return False   # employers Veddant does not want (e.g. ASU jobs)
        age = posted_age_hours(job.posted)
        if age is not None and age > self.max_age_hours:
            return False   # only jobs posted in the last day; old reposts are dropped

        # term check (available May-Dec 2027)
        explicit_2027 = any(t in text for t in self.prefer_terms)
        if not explicit_2027 and any(t in text for t in self.drop_terms):
            return False
        job.term_label = "Summer 2027" if "summer 2027" in text else ("Fall 2027" if "fall 2027" in text else "Unspecified")

        # role check
        best = None
        for name, fit, pats in self.groups:
            if any(p.search(title) for p in pats):
                if best is None or fit > best[1]:
                    best = (name, fit)
        if best is None:
            return False
        if any(p.search(title) for p in self.hard):
            return False
        if any(p.search(title) for p in self.exclude) and not any(p.search(title) for p in self.strong):
            return False
        job.role_type, job.cpt_fit = best

        # region
        job.region = detect_region(job.location)
        if job.region not in self.include_regions and job.region != "unknown":
            return False

        # description checks (only when the source gave one)
        desc = job.description or ""
        if desc:
            if any(p.search(desc) for p in self.drop_desc):
                return False
            if any(p.search(desc) for p in self.flag_desc):
                job.notes += "Says no sponsorship (CPT may still be fine; confirm with ISSC). "

        if job.region != "us" and job.region != "unknown":
            job.notes += "Outside the US: not CPT, ask ISSC about working abroad. "
        elif job.region == "unknown":
            job.notes += "Location unclear, check it. "

        job.tier = self.tier_of(job.company)
        job.score = self.score(job, explicit_2027)
        return True

    def score(self, job, explicit_2027):
        s = job.cpt_fit * 10 + self.interest.get(job.role_type, 0)
        s += {"automotive": 15, "goee": 15, "big": 8, "arizona": 6}.get(job.tier, 0)
        if AZ_RE.search(job.location or ""):
            s += 6   # Arizona: you can work while studying, no relocation
        if (job.posted or "")[:10] == datetime.now(timezone.utc).date().isoformat():
            s += 5   # posted today: apply first
        s += 10 if explicit_2027 else 0
        reg = self.regions.get(job.region)
        if reg:
            s += reg["bonus"]
        elif job.region == "unknown":
            s += 3
        return s


def other_platform_links(job) -> str:
    q = quote_plus(f"{job.title} {job.company}")
    return " | ".join([
        f"LinkedIn: https://www.linkedin.com/jobs/search/?keywords={q}",
        f"Indeed: https://www.indeed.com/jobs?q={q}",
        f"Glassdoor: https://www.glassdoor.com/Search/results.htm?keyword={q}",
    ])
