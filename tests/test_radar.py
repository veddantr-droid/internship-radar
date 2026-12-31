import os, sys, tempfile, shutil, unittest, csv, json
from unittest import mock
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import yaml
from radar import main as rmain, filters, sources, store
from radar.models import Job

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CFG = yaml.safe_load(open(os.path.join(ROOT, "config.yaml")))
COS = yaml.safe_load(open(os.path.join(ROOT, "companies.yaml")))
EV = filters.Evaluator(CFG, rmain.build_tiers(COS))


def J(title, company="Acme", loc="Phoenix, AZ", terms=None, desc=""):
    return Job("t", title + company + loc, company, title, loc, "https://x/apply", "", desc, terms or [])


class FilterTests(unittest.TestCase):
    def keep(self, j):
        return EV.evaluate(j)

    def test_keeps_sales_engineer_intern(self):
        j = J("Sales Engineer Intern, Summer 2027", "Siemens")
        self.assertTrue(self.keep(j)); self.assertEqual(j.cpt_fit, 3); self.assertEqual(j.tier, "goee")
        self.assertEqual(j.term_label, "Summer 2027")

    def test_drops_non_internship(self):
        self.assertFalse(self.keep(J("Senior Sales Manager")))
        self.assertFalse(self.keep(J("Internal Communications Manager")))   # 'internal' must not match 'intern'

    def test_drops_swe_but_not_marketing_with_engineer_word(self):
        self.assertFalse(self.keep(J("Software Engineer Intern")))
        self.assertTrue(self.keep(J("Marketing Intern - Engineering Programs")))

    def test_drops_old_terms(self):
        self.assertFalse(self.keep(J("Marketing Intern - Summer 2026")))
        self.assertFalse(self.keep(J("Marketing Intern", terms=["Fall 2026"])))
        self.assertTrue(self.keep(J("Marketing Intern", terms=["Summer 2027"])))

    def test_citizenship_dropped_no_sponsorship_flagged(self):
        self.assertFalse(self.keep(J("Business Development Intern", desc="Must be a U.S. citizen. Security clearance.")))
        j = J("Business Development Intern", desc="We are unable to sponsor visas.")
        self.assertTrue(self.keep(j)); self.assertIn("CPT", j.notes)

    def test_regions(self):
        self.assertEqual(filters.detect_region("Phoenix, AZ"), "us")
        self.assertEqual(filters.detect_region("Singapore"), "asia")
        self.assertEqual(filters.detect_region("Munich, Germany"), "europe")
        self.assertEqual(filters.detect_region("Toronto, Canada"), "other")
        self.assertEqual(filters.detect_region("Remote"), "unknown")
        self.assertEqual(filters.detect_region("Indianapolis, IN"), "us")   # 'IN' state vs 'India'
        self.assertFalse(self.keep(J("Marketing Intern", loc="Toronto, Canada")))

    def test_non_us_kept_but_scores_below_us_and_flagged(self):
        us, sg = J("Marketing Intern", "BMW Group", "Spartanburg, SC"), J("Marketing Intern", "BMW Group", "Singapore")
        self.assertTrue(self.keep(us)); self.assertTrue(self.keep(sg))
        self.assertGreater(us.score, sg.score); self.assertIn("not CPT", sg.notes)

    def test_priority_tiers_raise_score(self):
        a, b, c = J("Marketing Analytics Intern", "Ford Motor Company"), J("Marketing Analytics Intern", "Nike"), J("Marketing Analytics Intern", "Random LLC")
        for j in (a, b, c): self.assertTrue(self.keep(j))
        self.assertGreater(a.score, b.score); self.assertGreater(b.score, c.score)
        self.assertEqual((a.tier, b.tier, c.tier), ("automotive", "big", "other"))

    def test_alias_matching_does_not_overmatch(self):
        self.assertEqual(EV.tier_of("Ford Motor Company"), "automotive")
        self.assertEqual(EV.tier_of("Stanford University"), "other")      # contains 'ford' but is not Ford
        self.assertEqual(EV.tier_of("Minimax Corp"), "other")             # contains 'mini'
        self.assertEqual(EV.tier_of("Canyon Education Partners"), "other")   # contains 'ducati'
        self.assertEqual(EV.tier_of("Intercontinental Exchange"), "other")  # contains 'continental'
        self.assertEqual(EV.tier_of("Continental Automotive"), "automotive")
        self.assertEqual(EV.tier_of("BMW of North America"), "automotive")
        self.assertEqual(EV.tier_of("Henry Ford Health"), "other")
        self.assertEqual(EV.tier_of("Ford Motor Company"), "automotive")
        self.assertFalse(EV.evaluate(J("Accounting AI Solution Engineer Intern")))
        self.assertFalse(EV.evaluate(J("Channel Integration Engineer Co-op")))

    def test_tightened_role_filters(self):
        for t in ["Quantitative Financial Analytics Intern", "Data Engineering Intern - AI & Analytics", "Data Scientist Intern - Product Analytics",
                  "Product Management MBA Intern", "Agentic AI Graduate Intern - Data Science & Analytics", "Strategy Product Manager Intern"]:
            self.assertFalse(EV.evaluate(J(t)), t)
        for t in ["Marketing Analytics Intern", "Software Sales Intern", "Business Analyst Intern - Consumer Business Group", "Sales Data Analytics Intern",
                  "Customer Success Intern", "Product Marketing Intern", "AI Marketing Intern"]:
            self.assertTrue(EV.evaluate(J(t, terms=["Summer 2027"])), t)


class SourceParsingTests(unittest.TestCase):
    def fake(self, payload):
        r = mock.Mock(); r.json.return_value = payload; return mock.patch.object(sources, "_get", return_value=r)

    def test_greenhouse(self):
        with self.fake({"jobs": [{"id": 1, "title": "Sales Intern", "absolute_url": "u", "location": {"name": "Austin, TX"}, "updated_at": "t"}]}):
            j = sources.greenhouse({"name": "Co", "slug": "co"})[0]
        self.assertEqual((j.title, j.location, j.url), ("Sales Intern", "Austin, TX", "u"))

    def test_lever_and_ashby(self):
        with self.fake([{"id": "a", "text": "Marketing Intern", "hostedUrl": "h", "categories": {"location": "Dublin"}, "createdAt": 1700000000000}]):
            j = sources.lever({"name": "Co", "slug": "co"})[0]
        self.assertEqual((j.location, j.url), ("Dublin", "h")); self.assertTrue(j.posted.startswith("2023"))
        with self.fake({"jobs": [{"id": "b", "title": "GTM Intern", "location": "NYC", "jobUrl": "ju"}]}):
            self.assertEqual(sources.ashby({"name": "Co", "slug": "co"})[0].url, "ju")

    def test_simplify_filters_inactive_and_flags_sponsorship(self):
        data = [{"id": "1", "active": True, "is_visible": True, "company_name": "A", "title": "Sales Intern", "locations": ["NY, NY"],
                 "url": "u", "date_posted": 1700000000, "terms": ["Summer 2027"], "sponsorship": "U.S. Citizenship is Required"},
                {"id": "2", "active": False, "company_name": "B", "title": "X", "url": "u"}]
        with self.fake(data):
            out = sources.simplify(CFG)
        self.assertEqual(len(out), 1); self.assertFalse(EV.evaluate(out[0]))   # citizenship-required job dropped

    def test_adzuna_requires_keys(self):
        with mock.patch.dict(os.environ, {}, clear=True):
            with self.assertRaises(RuntimeError): sources.adzuna(CFG)


class EndToEnd(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        shutil.copy(os.path.join(ROOT, "config.yaml"), self.tmp); shutil.copy(os.path.join(ROOT, "companies.yaml"), self.tmp)
        os.makedirs(os.path.join(self.tmp, "data"))
        self.p = mock.patch.object(rmain, "P", lambda *a: os.path.join(self.tmp, *a)); self.p.start()
        self.pushed = []
        self.n1 = mock.patch.object(rmain.notify, "push", lambda rows, extra=0: self.pushed.append(("push", [r["title"] for r in rows])) or "push ok")
        self.n2 = mock.patch.object(rmain.notify, "email", lambda rows: self.pushed.append(("email", len(rows))) or "email ok")
        self.n1.start(); self.n2.start()

    def tearDown(self):
        mock.patch.stopall(); shutil.rmtree(self.tmp)

    def feed(self, jobs, fail=()):
        def fake_collect(cfg, companies, state, now, health, only=None, brands=(), boards=None):
            for k in fail: health[k] = {"ok": False, "jobs": 0, "error": "boom", "at": "x"}
            health["fake"] = {"ok": True, "jobs": len(jobs), "error": None, "at": "x"}
            return list(jobs)
        return mock.patch.object(rmain, "collect", fake_collect)

    def rows(self):
        return list(csv.DictReader(open(os.path.join(self.tmp, "data", "jobs.csv"), encoding="utf-8")))

    def test_first_run_seeds_without_alerts_then_alerts_only_on_new(self):
        a = J("Sales Engineer Intern - Summer 2027", "Siemens", "Phoenix, AZ")
        b = J("Marketing Analytics Intern", "Ford Motor Company", "Dearborn, MI")
        with self.feed([a, b]): rmain.main([])
        self.assertEqual(self.pushed, []); self.assertEqual(len(self.rows()), 2)          # seeded, silent
        with self.feed([a, b]): rmain.main([])
        self.assertEqual(self.pushed, []); self.assertEqual(len(self.rows()), 2)          # nothing new, no duplicates
        c = J("Product Marketing Intern - Summer 2027", "BMW Group", "Woodcliff Lake, NJ")
        d = J("Business Development Intern", "Tiny LLC", "Singapore")                      # below alert threshold? check below
        with self.feed([a, b, c, d]): rmain.main([])
        titles = [t for kind, t in self.pushed if kind == "push"][0]
        self.assertIn("Product Marketing Intern - Summer 2027", titles)
        rows = self.rows(); self.assertEqual(rows[0]["company"], "BMW Group")             # newest first
        self.assertEqual(len(rows), 4)
        self.assertTrue(rows[0]["other_platforms"].startswith("LinkedIn:"))
        self.assertEqual(rows[0]["priority"], "Automotive")

    def test_failing_source_is_reported_not_fatal(self):
        with self.feed([J("Marketing Intern", "Nike", "Portland, OR")], fail=["ats:Broken Co"]): rmain.main([])
        h = json.load(open(os.path.join(self.tmp, "data", "health.json")))
        self.assertFalse(h["ats:Broken Co"]["ok"]); self.assertTrue(h["fake"]["ok"])

    def test_cadence_gating(self):
        st = {"last_run": {"ats": 1000}}
        self.assertFalse(rmain.due(st, "ats", 10, 1000 + 300)); self.assertTrue(rmain.due(st, "ats", 10, 1000 + 600))
        self.assertTrue(rmain.due(st, "muse", 60, 1700000000))

    def test_every_feed_entry_has_required_fields(self):
        for c in COS:
            if c.get("ats") == "workday": self.assertTrue(all(c.get(k) for k in ("tenant", "wd", "site")), c["name"])
            elif c.get("ats") in ("oracle", "successfactors"): self.assertTrue(c.get("host") and (c.get("site") or c["ats"] == "successfactors"), c["name"])
            elif c.get("ats") == "eightfold": self.assertTrue(c.get("host") and c.get("domain"), c["name"])
            elif c.get("ats") and c["ats"] != "amazon": self.assertTrue(c.get("slug"), c["name"])
            self.assertIn(c["tier"], ("automotive", "goee", "big", "arizona"))

    def test_new_feed_readers_parse(self):
        from unittest import mock
        from radar import sources as S
        class R:
            def __init__(s, js=None, content=b"", code=200): s._j, s.content, s.status_code, s.headers = js, content, code, {}
            def json(s): return s._j
            def raise_for_status(s): pass
        wd = {"jobPostings": [{"title": "Marketing Intern", "externalPath": "/job/Tempe-AZ/Marketing-Intern_R1", "locationsText": "Tempe, AZ",
                               "postedOn": "Posted Today", "bulletFields": ["R1"]}]}
        with mock.patch.object(S.requests, "post", return_value=R(wd)):
            j = S.workday({"name": "X", "tenant": "wf", "wd": "wd1", "site": "Jobs", "host": "myworkdaysite"})[0]
        self.assertEqual(j.url, "https://wd1.myworkdaysite.com/recruiting/wf/Jobs/job/Tempe-AZ/Marketing-Intern_R1")
        self.assertEqual(len(j.posted), 10)
        orc = {"items": [{"requisitionList": [{"Id": "77", "Title": "Sales Intern", "PrimaryLocation": "Dallas, TX", "PostedDate": "2026-12-30"}]}]}
        with mock.patch.object(S, "_get", return_value=R(orc)):
            j = S.oracle({"name": "TI", "host": "edbz.fa.us2.oraclecloud.com", "site": "CX"})[0]
        self.assertEqual(j.url, "https://edbz.fa.us2.oraclecloud.com/hcmUI/CandidateExperience/en/sites/CX/job/77")
        rss = b"<rss><channel><item><title>Marketing Intern (Woodcliff Lake, NJ, US)</title><link>https://jobs.bmwgroup.com/job/x/123/</link></item></channel></rss>"
        with mock.patch.object(S, "_get", return_value=R(content=rss)):
            j = S.successfactors({"name": "BMW Group", "host": "jobs.bmwgroup.com"})[0]
        self.assertEqual((j.title, j.location, j.ext_id), ("Marketing Intern", "Woodcliff Lake, NJ, US", "123"))
        self.assertEqual(S._wd_posted("Posted 30+ Days Ago")[:2], "20")


if __name__ == "__main__":
    unittest.main(verbosity=1)


class DiscoverTests(unittest.TestCase):
    def test_brands_load_and_tag(self):
        from radar import discover
        b = discover.load_brands(yaml.safe_load(open(os.path.join(ROOT, "brands.yaml"))))
        self.assertGreater(len(b), 300)
        names = {x["name"]: x for x in b}
        self.assertEqual(names["Glossier"]["tier"], "big")
        self.assertIn("glossier", names["Glossier"]["slugs"])
        ev = filters.Evaluator(CFG, rmain.build_tiers(COS, b))
        self.assertEqual(ev.tier_of("Sephora"), "big")
        self.assertEqual(ev.tier_of("Siemens"), "goee")          # companies.yaml wins
        self.assertEqual(ev.tier_of("Zoox"), "automotive")

    def test_probe_rejects_wrong_greenhouse_company(self):
        from radar import discover
        class R:
            def __init__(s, code, data): s.status_code, s._d = code, data
            def json(s): return s._d
        def fake_get(url, **kw):
            if "greenhouse" in url: return R(200, {"name": "Totally Different Inc"})
            return R(404, {})
        with mock.patch("radar.discover.requests.get", side_effect=fake_get):
            self.assertIsNone(discover.probe({"name": "Glossier", "slugs": ["glossier"]}))
        def good_get(url, **kw):
            if "greenhouse" in url: return R(200, {"name": "Glossier"})
            return R(404, {})
        with mock.patch("radar.discover.requests.get", side_effect=good_get):
            self.assertEqual(discover.probe({"name": "Glossier", "slugs": ["glossier"]}), {"ats": "greenhouse", "slug": "glossier"})

    def test_run_records_and_fetches(self):
        from radar import discover
        boards = {}
        with mock.patch("radar.discover.probe", side_effect=lambda b: {"ats": "greenhouse", "slug": b["slugs"][0]} if b["name"] == "Waymo" else None), \
             mock.patch.dict("radar.sources.ATS", {"greenhouse": lambda c: [Job("greenhouse", "1", c["name"], "Marketing Intern", "Phoenix, AZ", "https://x", "")]}):
            jobs, summary = discover.run([{"name": "Waymo", "tier": "automotive", "slugs": ["waymo"]},
                                          {"name": "Nope", "tier": "big", "slugs": ["nope"]}], boards, now=1000.0)
        self.assertTrue(boards["Waymo"]["ok"]); self.assertFalse(boards["Nope"]["ok"])
        self.assertEqual(len(jobs), 1); self.assertIn("1 working", summary.replace("feeds ", ""))
