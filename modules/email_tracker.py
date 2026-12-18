# Author:     Aditi
# GitHub:     https://github.com/aditisinghaditi/auto_job_applier
# Copyright (C) 2026 Aditi
# License:    GNU Affero General Public License v3.0 (part of a fork of
#             https://github.com/GodsScion/Auto_job_applier_linkedIn)

'''
Track replies to your applications by reading your mailbox (read-only, over IMAP).

Each email that mentions a company you applied to is matched to that application and
classified as Viewed / Acknowledged / Assessment / Interview / Offer / Rejected.
Results are stored in "all excels/application_status.json" (git-ignored); the bot's
applications CSV is never modified.

Credentials come from config/secrets.py: email_address, email_app_password, imap_server.
For Gmail, use an App Password (Google Account > Security > 2-Step Verification > App passwords).
'''
from __future__ import annotations

import csv
import email
import imaplib
import json
import os
import re
import threading
from datetime import datetime, timedelta
from email import policy
from email.utils import parseaddr, parsedate_to_datetime

APPLIED_CSV = "all excels/all_applied_applications_history.csv"
STATUS_FILE = "all excels/application_status.json"

# Higher rank = further along. Rejected/Offer are handled specially in _current_status.
STATUSES = ["Applied", "Viewed", "Acknowledged", "Assessment", "Interview", "Offer", "Rejected"]
RANK = {"Applied": 0, "Viewed": 1, "Acknowledged": 2, "Assessment": 3, "Interview": 4, "Offer": 5, "Rejected": 5}

_RULES = [  # checked in this order; first match wins unless rules conflict
    ("Offer", r"\b(pleased|happy|delighted) to (extend|offer)|\boffer letter\b|\bextend (you )?an offer\b"),
    ("Rejected", r"\bunfortunately\b|\bnot (to )?(be )?mov(e|ing) forward\b|\b(move|moving|proceed|proceeding) forward with other\b"
                 r"|\bwill not be (moving|proceeding|progressing)\b|\bnot been (selected|shortlisted)\b|\bposition has been filled\b"
                 r"|\bpursue other candidates\b|\bregret to inform\b|\bno longer (under consideration|being considered)\b"
                 r"|\bdecided not to (proceed|move)\b|\bnot a (match|fit) at this time\b|\bother candidates whose\b"),
    ("Interview", r"\binterview (invitation|invite|request|reminder|scheduled)\b|\b(screening|technical|l1|l2) interview\b|\binvite you (to|for) (an? )?(interview|call|conversation|chat)\b"
                  r"|\bschedule (an?|your|the)? ?(interview|call|chat|phone screen|meeting)\b|\bavailability for (an? )?(call|interview|chat)\b"
                  r"|\bcalendly\.com\b|\bnext (round|step|stage) (of|in) (the|our) (interview|hiring|process)|\bphone screen\b"),
    ("Assessment", r"\b(online|technical|coding) (assessment|test|challenge)\b|\btake[- ]home\b|\bhackerrank\b|\bcodility\b"
                   r"|\bcodesignal\b|\btestgorilla\b|\bcomplete (the|this|an?) assessment\b"),
    ("Viewed", r"\byour application was viewed\b|\bviewed your application\b"),
    ("Acknowledged", r"\b(received|reviewing|review) your application\b|\bthank(s| you) for (applying|your application|your interest)\b"
                     r"|\bapplication (has been |was )?(received|submitted)\b|\bwe('ve| have) received\b"),
]
_IGNORE = r"\byour application was sent to\b|\bjoin (the|our) .{0,40}community\b|\bmeetup\.com\b|\bwebinar\b|\bjobs? (you may be interested|alert|recommendations?)\b|\bnew jobs? (for|matching)\b"
_SEARCH_TERMS = ("application OR applying OR applied OR interview OR unfortunately OR assessment OR candidacy "
                 "OR \"next steps\" OR offer OR position OR role")
_SUFFIXES = r"\b(inc|llc|ltd|limited|pvt|private|corp|corporation|co|gmbh|bv|plc|llp|technologies|technology|solutions|group|india|us|usa|global)\b\.?"

_lock = threading.Lock()


# ----------------------------------------------------------------------------- storage

def load_status() -> dict:
    try:
        with open(STATUS_FILE, encoding="utf-8") as f:
            return json.load(f)
    except (FileNotFoundError, json.JSONDecodeError):
        return {"jobs": {}, "seen": [], "last_sync": None, "last_result": None}


def save_status(data: dict) -> None:
    os.makedirs(os.path.dirname(STATUS_FILE), exist_ok=True)
    tmp = STATUS_FILE + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=1, ensure_ascii=False)
    os.replace(tmp, STATUS_FILE)


def load_applications(path: str = APPLIED_CSV) -> list[dict]:
    try:
        with open(path, encoding="utf-8") as f:
            rows = list(csv.DictReader(f))
    except FileNotFoundError:
        return []
    apps = []
    for r in rows:
        try:
            applied = datetime.fromisoformat(r["Date Applied"][:19])
        except ValueError:
            applied = None
        apps.append({"id": r["Job ID"], "title": r["Title"], "company": r["Company"], "applied": applied,
                     "key": company_key(r["Company"])})
    return apps


def _current_status(events: list[dict]) -> str:
    status = "Applied"
    for ev in sorted(events, key=lambda e: e["date"]):
        s = ev["status"]
        if ev.get("manual") or s in ("Rejected", "Offer") or status == "Rejected" and RANK[s] >= RANK["Assessment"]:
            status = s
        elif status != "Rejected" and RANK[s] >= RANK[status]:
            status = s
    return status


def set_manual_status(job_id: str, status: str) -> dict:
    if status not in STATUSES:
        raise ValueError(f"Unknown status {status!r}")
    with _lock:
        data = load_status()
        job = data["jobs"].setdefault(job_id, {"events": []})
        job["events"].append({"status": status, "date": datetime.now().isoformat(timespec="seconds"),
                              "subject": "Set manually", "from": "", "manual": True})
        job["status"] = _current_status(job["events"])
        save_status(data)
        return job


# ----------------------------------------------------------------------------- matching & classification

def company_key(name: str) -> str:
    k = re.sub(r"\s+-\s+.*$", "", (name or "").lower())        # "Agile Tech - Your Technology Partner" -> "agile tech"
    k = re.sub(r"\s+", " ", re.sub(r"[^\w&.+ ]", " ", k)).strip(" .")
    stripped = re.sub(r"\s+", " ", re.sub(_SUFFIXES, " ", k)).strip(" .")
    return stripped if (len(stripped) >= 7 or " " in stripped) else k   # "Global Health" stays "global health", not "health"


def _company_regex(key: str) -> re.Pattern:
    # one optional trailing letter: older rows of the history CSV lost the company's last character
    return re.compile(r"(?<![\w])" + re.escape(key) + r"\w?(?![\w])", re.I)


def _title_words(title: str) -> set:
    return {w for w in re.findall(r"[a-z]{3,}", title.lower())} - {"senior", "engineer", "the", "and", "for", "with", "remote", "remot"}


def _title_overlap(title: str, text: str) -> int:
    return sum(1 for w in _title_words(title) if re.search(r"\b" + w, text))


_LINKEDIN = [  # LinkedIn job notifications: (subject pattern, status). None = ignore (bot already knows).
    (re.compile(r"^your application to (?P<title>.+?) at (?P<co>.+)$", re.I), "Rejected"),   # template email_jobs_application_rejected
    (re.compile(r"^your application was viewed by (?P<co>.+)$", re.I), "Viewed"),
    (re.compile(r"^your application was sent to (?P<co>.+)$", re.I), None),
]
_GENERIC_KEYS = {"unknown", "confidential", "stealth startu", "stealth startup", "stealt", "stealth", "applicant",
                 "linkedin", "linkedi", "grow", "develo",
                 "remote", "hiring", "careers", "jobs", "talent", "global", "people", "digital", "tech", "ai"}


def linkedin_notice(msg: dict):
    """For a LinkedIn job notification returns (company, title, status); otherwise None."""
    if not msg["from_domain"].endswith("linkedin.com"):
        return None
    subj = re.sub(r"\s+", " ", msg["subject"]).strip()
    for rx, status in _LINKEDIN:
        m = rx.match(subj)
        if m:
            if status == "Rejected" and "application_rejected" not in msg["body"] and re.search(r"\binterview\b", msg["body"], re.I):
                status = None                                    # unusual template: leave it to the rules/AI
            return m.group("co").strip(" ."), (m.groupdict().get("title") or "").strip(), status
    return ("", "", None)                                        # other LinkedIn mail (InMail, alerts, newsletters): ignore


def _domain_match(key: str, domain: str) -> bool:
    k = key.replace(" ", "")
    return any(label == k or (label.startswith(k) and len(label) - len(k) <= 1) for label in domain.split("."))


def match_application(msg: dict, apps: list[dict]) -> dict | None:
    li = linkedin_notice(msg)
    if li is not None:
        company, title, _ = li
        if not company:
            return None
        head, body = company.lower(), title.lower()
    else:
        head = f"{msg['from_name']} {msg['subject']}".lower()
        body = msg["body"][:4000].lower()
    found = []
    for a in apps:
        if len(a["key"]) < 3 or a["key"] in _GENERIC_KEYS:
            continue
        rx = _company_regex(a["key"])
        if li is not None:
            in_head = bool(rx.search(head))
            if in_head and body and _title_words(a["title"]) and _title_overlap(a["title"], body) == 0:
                continue                                         # same company, different job
        elif len(a["key"]) < 6:                                  # short names ("Rok", "Apic"): sender only
            in_head = _domain_match(a["key"], msg["from_domain"]) or bool(rx.search(msg["from_name"].lower()))
        else:
            in_head = bool(rx.search(head)) or _domain_match(a["key"], msg["from_domain"])
        if in_head or (li is None and len(a["key"]) >= 8 and rx.search(body)):
            if a["applied"] and msg["date"] and a["applied"] > msg["date"] + timedelta(days=1):
                continue                                     # email is older than the application
            found.append((in_head, len(a["key"]), _title_overlap(a["title"], head + " " + body),
                          a["applied"] or datetime.min, a))
    if not found:
        return None
    found.sort(key=lambda t: t[:4], reverse=True)               # header match > longer name > title overlap > most recent
    best = found[0][4]
    same_company = [f for f in found if f[4]["key"] == best["key"]]
    if len(same_company) > 1:                                    # several jobs at this company: the title must match
        words = _title_words(best["title"])
        if not words or found[0][2] < max(2, 0.6 * len(words)):
            return None
    return best


def classify_rules(msg: dict) -> tuple[str | None, bool]:
    """Returns (status, ambiguous)."""
    li = linkedin_notice(msg)
    if li is not None:
        return li[2], False
    text = f"{msg['subject']}\n{msg['body'][:6000]}"
    # drop conditional sentences: "If you don't hear from us, it means we're not moving forward"
    text = re.sub(r"[^.!?\n]*\bif (you|we)\b[^.!?\n]*[.!?]?", " ", text, flags=re.I)
    if re.search(_IGNORE, text, re.I) and not re.search(_RULES[1][1], text, re.I):
        return None, False
    hits = [s for s, rx in _RULES if re.search(rx, text, re.I)]
    if not hits:
        return None, True
    if "Rejected" in hits and ("Interview" in hits or "Assessment" in hits or "Offer" in hits):
        return hits[0], True                                    # mixed signals -> let the AI decide if enabled
    return hits[0], False


def classify_ai(msg: dict, app: dict) -> str | None:
    from modules.resume_tailor import _chat_json
    system = ("You classify an email a job applicant received about one application. Reply JSON "
              '{"status": one of ["Viewed","Acknowledged","Assessment","Interview","Offer","Rejected","None"]}. '
              "Use None for newsletters, job alerts, recruiter spam about other roles, or anything not about this application.")
    user = (f"Application: {app['title']} at {app['company']}\n\nFrom: {msg['from_name']} <{msg['from_domain']}>\n"
            f"Subject: {msg['subject']}\n\n{msg['body'][:1500]}")
    status = str(_chat_json(system, user).get("status", "None"))
    return status if status in STATUSES else None


# ----------------------------------------------------------------------------- mailbox

def _text_of(m: email.message.EmailMessage) -> str:
    part = m.get_body(preferencelist=("plain", "html"))
    if part is None:
        return ""
    try:
        text = part.get_content()
    except Exception:
        text = (part.get_payload(decode=True) or b"").decode("utf-8", "replace")
    if part.get_content_type() == "text/html":
        text = re.sub(r"(?is)<(script|style).*?</\1>", " ", text)
        text = re.sub(r"<[^>]+>", " ", text)
        text = re.sub(r"&nbsp;|&#160;", " ", text).replace("&amp;", "&")
    return re.sub(r"\s+", " ", text).strip()


def _parse(raw: bytes) -> dict:
    m = email.message_from_bytes(raw, policy=policy.default)
    name, addr = parseaddr(str(m.get("From", "")))
    try:
        date = parsedate_to_datetime(str(m.get("Date"))).astimezone().replace(tzinfo=None)
    except Exception:
        date = None
    return {"id": str(m.get("Message-ID", "")).strip(), "from_name": name, "from_addr": addr.lower(),
            "from_domain": addr.split("@")[-1].lower(), "subject": str(m.get("Subject", "")), "date": date,
            "body": _text_of(m)}


def fetch_messages(since: datetime, log=print, max_messages: int = 1500) -> list[dict]:
    from config import secrets
    addr = getattr(secrets, "email_address", "")
    pwd = getattr(secrets, "email_app_password", "")
    server = getattr(secrets, "imap_server", "imap.gmail.com")
    if not addr or not pwd:
        raise RuntimeError("Set email_address and email_app_password in config/secrets.py first.")
    pwd = pwd.replace(" ", "")  # Google shows app passwords as "abcd efgh ijkl mnop"
    M = imaplib.IMAP4_SSL(server)
    try:
        try:
            M.login(addr, pwd)
        except imaplib.IMAP4.error as e:
            msg = e.args[0].decode(errors="replace") if e.args and isinstance(e.args[0], bytes) else str(e)
            hint = ""
            if "gmail" in server and ("Application-specific" in msg or "AUTHENTICATIONFAILED" in msg or len(pwd) != 16):
                hint = (" Gmail needs a 16-letter App Password, not your normal password: "
                        "turn on 2-Step Verification, then create one at https://myaccount.google.com/apppasswords "
                        "and put it in email_app_password in config/secrets.py.")
            raise RuntimeError(f"Email login failed: {msg}.{hint}") from None
        gmail = "gmail" in server
        box = '"[Gmail]/All Mail"' if gmail else "INBOX"
        if M.select(box, readonly=True)[0] != "OK":
            M.select("INBOX", readonly=True)
        days = max(1, (datetime.now() - since).days + 1)
        if gmail:
            query = f"newer_than:{days}d -in:sent -in:chats ({_SEARCH_TERMS})"
            quoted = '"' + query.replace("\\", "\\\\").replace('"', '\\"') + '"'  # IMAP quoted string
            typ, data = M.search(None, "X-GM-RAW", quoted.encode())
        else:
            typ, data = M.search(None, "SINCE", since.strftime("%d-%b-%Y"))
        ids = data[0].split()[-max_messages:] if typ == "OK" else []
        log(f"[email] {len(ids)} candidate emails since {since:%Y-%m-%d}")
        out = []
        for i in range(0, len(ids), 50):
            typ, chunk = M.fetch(b",".join(ids[i:i + 50]), "(BODY.PEEK[])")
            for item in chunk:
                if isinstance(item, tuple):
                    try:
                        out.append(_parse(item[1]))
                    except Exception as e:
                        log(f"[email] could not parse one message: {e}")
        return out
    finally:
        try:
            M.logout()
        except Exception:
            pass


# ----------------------------------------------------------------------------- sync

def sync(days: int | None = None, use_ai: bool | None = None, dry_run: bool = False, log=print) -> dict:
    """Read new emails, update application statuses. Returns a summary dict."""
    if not _lock.acquire(blocking=False):
        return {"error": "A sync is already running."}
    try:
        try:
            from config.settings import email_use_ai, email_lookback_days
        except ImportError:
            email_use_ai, email_lookback_days = True, 60
        use_ai = email_use_ai if use_ai is None else use_ai
        data = load_status()
        apps = load_applications()
        if not apps:
            return {"error": "No applications found in " + APPLIED_CSV}
        if days is not None:
            since = datetime.now() - timedelta(days=days)
        elif data.get("last_sync"):
            since = datetime.fromisoformat(data["last_sync"]) - timedelta(days=2)
        else:
            since = datetime.now() - timedelta(days=email_lookback_days)
        return _process(data, apps, fetch_messages(since, log), use_ai, dry_run, log)
    finally:
        _lock.release()


def ingest(messages: list[dict], use_ai: bool = False, dry_run: bool = False, log=print) -> dict:
    """Process already-fetched emails (dicts with id, from_name, from_addr, from_domain, subject, body, date)."""
    with _lock:
        return _process(load_status(), load_applications(), messages, use_ai, dry_run, log)


def _process(data: dict, apps: list[dict], messages: list[dict], use_ai: bool, dry_run: bool, log) -> dict:
    seen = set(data.get("seen", []))
    msgs = [m for m in messages if m["id"] not in seen]
    changed, matched, ai_calls = {}, 0, 0
    for m in sorted(msgs, key=lambda m: m["date"] or datetime.min):
        seen.add(m["id"])
        app = match_application(m, apps)
        if not app:
            continue
        status, ambiguous = classify_rules(m)
        if ambiguous and use_ai:
            try:
                status = classify_ai(m, app); ai_calls += 1
            except Exception as e:
                log(f"[email] AI classification failed ({e}); using rules")
        if not status:
            continue
        matched += 1
        job = data["jobs"].setdefault(app["id"], {"events": []})
        if any(e.get("message_id") == m["id"] for e in job["events"]):
            continue
        job["events"].append({"status": status, "date": (m["date"] or datetime.now()).isoformat(timespec="seconds"),
                              "subject": m["subject"][:200], "from": m["from_addr"], "message_id": m["id"]})
        new = _current_status(job["events"])
        if new != job.get("status"):
            changed[app["id"]] = {"company": app["company"], "title": app["title"], "from": job.get("status", "Applied"), "to": new}
        job["status"] = new
        log(f"[email] {app['company']} | {app['title'][:40]} -> {status}  ({m['subject'][:60]})")
    result = {"checked": len(msgs), "matched": matched, "changed": len(changed), "ai_calls": ai_calls,
              "changes": list(changed.values()), "at": datetime.now().isoformat(timespec="seconds")}
    if not dry_run:
        data["seen"] = sorted(seen)[-20000:]
        data["last_sync"] = result["at"]
        data["last_result"] = {k: v for k, v in result.items() if k != "changes"}
        save_status(data)
    return result
