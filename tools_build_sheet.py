"""Builds Internship Radar Tracker.xlsx from companies.yaml + data/jobs.csv (run any time to refresh the Excel copy)."""
import csv, yaml
from urllib.parse import quote_plus
from openpyxl import Workbook
from openpyxl.styles import Font, PatternFill, Alignment
from openpyxl.utils import get_column_letter

NAVY = "1B2A41"
cos = yaml.safe_load(open("companies.yaml"))
rows = list(csv.DictReader(open("data/jobs.csv", encoding="utf-8")))
wb = Workbook()

def style_header(ws, widths):
    for i, w in enumerate(widths, 1):
        c = ws.cell(row=1, column=i)
        c.font = Font(bold=True, color="FFFFFF"); c.fill = PatternFill("solid", fgColor=NAVY)
        c.alignment = Alignment(vertical="center", wrap_text=True)
        ws.column_dimensions[get_column_letter(i)].width = w
    ws.freeze_panes = "A2"; ws.row_dimensions[1].height = 22

# --- Live jobs
ws = wb.active; ws.title = "Live jobs"
cols = ["Date found (UTC)", "Score", "Priority", "Company", "Job", "Location", "Region", "Role type", "CPT fit (1-3)",
        "Term", "Apply (company link)", "Other platforms", "Source", "Notes", "My status"]
ws.append(cols); style_header(ws, [16, 7, 14, 24, 44, 26, 9, 18, 9, 12, 16, 16, 12, 40, 14])
for r in rows:
    ws.append([r["first_seen_utc"], int(r["score"]), r["priority"], r["company"], r["title"], r["location"], r["region"],
               r["role_type"], int(r["cpt_fit_1to3"]), r["term"], r["apply_link"], r["other_platforms"], r["source"], r["notes"], ""])
    n = ws.max_row
    ws.cell(n, 11).value = f'=HYPERLINK("{r["apply_link"]}","Apply")' if len(r["apply_link"]) < 250 else r["apply_link"]
    ws.cell(n, 11).font = Font(color="0563C1", underline="single")
    first = r["other_platforms"].split(" | ")[0].replace("LinkedIn: ", "")
    ws.cell(n, 12).value = f'=HYPERLINK("{first}","LinkedIn search")' if len(first) < 250 else first
    ws.cell(n, 12).font = Font(color="0563C1", underline="single")
ws.auto_filter.ref = f"A1:O{max(ws.max_row,2)}"

# --- Target companies
wc = wb.create_sheet("Target companies")
wc.append(["Priority", "Company", "Careers page", "Search their internships", "Live feed in bot?", "Note"])
style_header(wc, [16, 30, 16, 22, 16, 60])
label = {"automotive": "1 Automotive", "goee": "2 GOEE partner", "big": "3 Big brand"}
for c in sorted(cos, key=lambda c: (label[c["tier"]], c["name"])):
    q = quote_plus(f"{c['name']} internship summer 2027 sales marketing")
    wc.append([label[c["tier"]], c["name"], "", "", "Yes" if c.get("ats") else "No (found via job boards)",
               (c.get("note", "") + (" | feed address untested, health report will confirm" if c.get("verify") else "")).strip(" |")])
    n = wc.max_row
    if c.get("careers"):
        wc.cell(n, 3).value = f'=HYPERLINK("{c["careers"]}","Careers")'; wc.cell(n, 3).font = Font(color="0563C1", underline="single")
    else:
        wc.cell(n, 3).value = "search only"
    wc.cell(n, 4).value = f'=HYPERLINK("https://www.google.com/search?q={q}","Google search")'
    wc.cell(n, 4).font = Font(color="0563C1", underline="single")
wc.auto_filter.ref = f"A1:F{wc.max_row}"

# --- Apply platforms
wp = wb.create_sheet("Where else to apply")
wp.append(["Region", "Platform", "Link", "Best for", "Set this up"])
style_header(wp, [12, 26, 38, 46, 52])
P = [
 ("US", "ASU Handshake", "https://joinhandshake.com", "Employers recruiting ASU students; many mark CPT-friendly", "Log in with ASU, set job alerts for 'intern' + sales/marketing"),
 ("US", "LinkedIn Jobs", "https://www.linkedin.com/jobs/", "Widest coverage, Easy Apply", "Save searches with email alerts: 'sales intern', 'marketing intern', 'product marketing intern' (filter: Internship, Past 24 hours)"),
 ("US", "Indeed", "https://www.indeed.com/", "Volume, small and mid companies", "Create alerts, date posted: last 24 hours"),
 ("US", "Glassdoor", "https://www.glassdoor.com/", "Salary and interview info plus listings", "Alerts for 'intern' roles at your tier-1 companies"),
 ("US", "Simplify", "https://simplify.jobs/", "Tracks applications, autofills forms", "Use its autofill to save time on each application"),
 ("US", "WayUp", "https://www.wayup.com/", "Early-career roles at big brands", "Profile + alerts"),
 ("US", "RippleMatch", "https://ripplematch.com/", "Matches students with employers hiring interns", "Profile; check 'F-1 / need sponsorship' honestly"),
 ("US", "Parker Dewey", "https://www.parkerdewey.com/", "Short paid projects (micro-internships) that build a resume", "Good while you wait for summer offers"),
 ("US", "Wellfound (AngelList)", "https://wellfound.com/", "Startups, tech sales and growth roles", "Filter Internship + Marketing/Sales"),
 ("US", "Work at a Startup (YC)", "https://www.workatastartup.com/", "Y Combinator startups", "Filter Internship"),
 ("US", "Built In", "https://builtin.com/", "Tech company roles by city (Phoenix, Austin, NYC)", "Alerts by city"),
 ("US", "ZipRecruiter", "https://www.ziprecruiter.com/", "Volume", "Alerts"),
 ("Asia", "MyCareersFuture (Singapore)", "https://www.mycareersfuture.gov.sg/", "Official Singapore job portal", "Search 'intern' + sales/marketing"),
 ("Asia", "JobStreet (Singapore)", "https://www.jobstreet.com.sg/", "Singapore listings", "Alerts"),
 ("Asia", "Glints", "https://glints.com/", "SE Asia internships", "Filter internship"),
 ("Asia", "Internshala (India)", "https://internshala.com/", "India internships, many sales/marketing", "Alerts for marketing, sales, business development"),
 ("Asia", "Naukri (India)", "https://www.naukri.com/", "India jobs and internships", "Alerts"),
 ("Europe", "Welcome to the Jungle", "https://www.welcometothejungle.com/", "Europe startups and scale-ups, many in English", "Filter internship"),
 ("Europe", "JobTeaser", "https://www.jobteaser.com/", "European student internships", "Create profile"),
 ("Europe", "StepStone", "https://www.stepstone.de/", "Germany and wider Europe", "Search 'Praktikum' + 'intern'"),
 ("All", "Company career pages", "", "Fastest and most reliable; the bot checks many of these for you", "Use the 'Target companies' tab"),
]
for p in P:
    wp.append([p[0], p[1], "", p[3], p[4]])
    n = wp.max_row
    if p[2]:
        wp.cell(n, 3).value = f'=HYPERLINK("{p[2]}","{p[2]}")'; wp.cell(n, 3).font = Font(color="0563C1", underline="single")

# --- How it works
wh = wb.create_sheet("How this works")
for line in [
 "INTERNSHIP RADAR: how this sheet fills itself",
 "1. A bot on GitHub checks company career feeds and job boards every ~10 minutes, around the clock.",
 "2. New internships that match your roles are added to data/jobs.csv in your GitHub repo and sent to your phone and email.",
 "3. In Google Sheets, put this in cell A2 of a tab called 'Bot feed' to pull the live list: =IMPORTDATA(\"https://raw.githubusercontent.com/YOUR_USERNAME/internship-radar/main/data/jobs.csv\")",
 "   (Google refreshes IMPORTDATA about hourly. The phone and email alerts are the instant part.)",
 "4. Score: CPT fit (tech sales, analytics, product marketing score highest) + automotive/GOEE/big-brand bonus + Summer 2027 + US bonus.",
 "5. Outside-US jobs (Singapore, Europe, Asia) are included but marked: they are NOT CPT. Ask ISSC before accepting.",
 "6. The bot never applies for you. Open the link and apply yourself, fast.",
 "Starter rows on the 'Live jobs' tab come from a community internship list and are NOT alerts.",
]:
    wh.append([line])
wh.column_dimensions["A"].width = 150; wh["A1"].font = Font(bold=True, size=13)
wb.save("Internship Radar Tracker.xlsx"); print("saved", len(rows), "jobs,", len(cos), "companies")
