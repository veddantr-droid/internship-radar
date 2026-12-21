from dataclasses import dataclass, field


@dataclass
class Job:
    source: str
    ext_id: str
    company: str
    title: str
    location: str = ""
    url: str = ""
    posted: str = ""
    description: str = ""
    terms: list = field(default_factory=list)
    # filled in by filters.evaluate()
    tier: str = "other"
    role_type: str = ""
    cpt_fit: int = 0
    region: str = "unknown"
    term_label: str = "Unspecified"
    score: int = 0
    notes: str = ""

    @property
    def key(self):
        import re
        norm = lambda s: re.sub(r"[^a-z0-9]+", " ", (s or "").lower()).strip()
        return f"{norm(self.company)}|{norm(self.title)}|{norm(self.location)}"
