import os
import smtplib
import ssl
from email.message import EmailMessage
import requests


def push(job_rows, extra_count=0):
    """Phone push via ntfy.sh (install the free ntfy app and subscribe to your secret topic)."""
    topic = os.environ.get("NTFY_TOPIC")
    if not topic:
        return "ntfy skipped (NTFY_TOPIC not set)"
    sent = 0
    for r in job_rows:
        title = f"New: {r['title']} at {r['company']}"[:200]
        body = f"{r['location'] or 'Location n/a'} | score {r['score']} | {r['priority'] or r['role_type']}"
        requests.post(f"https://ntfy.sh/{topic}", data=body.encode("utf-8"), timeout=20,
                      headers={"Title": title.encode("utf-8"), "Click": r["apply_link"], "Priority": "high",
                               "Tags": "briefcase"})
        sent += 1
    if extra_count:
        requests.post(f"https://ntfy.sh/{topic}", data=f"+{extra_count} more new internships, see your sheet".encode(),
                      timeout=20, headers={"Title": "More internships found"})
    return f"ntfy sent {sent}"


def email(job_rows):
    user, pw = os.environ.get("SMTP_USER"), os.environ.get("SMTP_PASS")
    to = os.environ.get("ALERT_EMAIL", user)
    if not (user and pw):
        return "email skipped (SMTP_USER / SMTP_PASS not set)"
    msg = EmailMessage()
    msg["Subject"] = f"{len(job_rows)} new internship{'s' if len(job_rows) != 1 else ''} found"
    msg["From"], msg["To"] = user, to
    lines = []
    for r in job_rows:
        lines.append(f"{r['company']}: {r['title']}\n  {r['location']} | score {r['score']} | {r['priority'] or r['role_type']} | {r['term']}\n"
                     f"  Apply: {r['apply_link']}\n  {r['notes']}\n")
    msg.set_content("\n".join(lines))
    with smtplib.SMTP_SSL("smtp.gmail.com", 465, context=ssl.create_default_context()) as s:
        s.login(user, pw)
        s.send_message(msg)
    return f"email sent ({len(job_rows)} jobs)"
