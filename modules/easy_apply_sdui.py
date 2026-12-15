# Author:     Aditi
# GitHub:     https://github.com/aditisinghaditi/auto_job_applier
# Copyright (C) 2026 Aditi
# License:    GNU Affero General Public License v3.0 (part of a fork of
#             https://github.com/GodsScion/Auto_job_applier_linkedIn)

'''
Easy Apply for LinkedIn's 2026 "SDUI" dialog:
  <dialog data-testid="dialog"> ... <div data-sdui-screen="...easyapply.EasyApply"> ... <footer><button>Next</button></footer>

Fields are plain <label for=ID> + <select|input|textarea id=ID>, radio/checkbox groups are <fieldset><legend>.
Answers: config values -> cached answers -> AI (truthful, uses master resume + JD) -> safe fallback.
'''
from __future__ import annotations

import json
import os
import re
import time
from datetime import datetime

from selenium.webdriver.common.by import By
from selenium.webdriver.common.keys import Keys
from selenium.webdriver.support.select import Select
from selenium.common.exceptions import NoSuchElementException, StaleElementReferenceException

from config.personals import first_name, middle_name, last_name, phone_number, current_city, street, state, zipcode, country, ethnicity, gender, disability_status, veteran_status
from config.questions import (years_of_experience, require_visa, website, linkedIn, us_citizenship, desired_salary, current_ctc,
                              notice_period, linkedin_headline, linkedin_summary, cover_letter, recent_employer, confidence_level,
                              pause_before_submit, pause_at_failed_question)
from config.settings import follow_companies, run_in_background
from config.search import did_masters
try:
    from config.settings import ask_new_questions
except ImportError:
    ask_new_questions = True
from modules.helpers import print_lg

ANSWERS_CACHE = "config/answers_cache.json"
DIALOG_XPATH = "//dialog[@open and (.//*[contains(@data-sdui-screen,'asyApply')] or .//h2[starts-with(normalize-space(),'Apply to')])]"

full_name = " ".join(p for p in [first_name.strip(), middle_name.strip() if middle_name.strip() not in ("", "NA") else "", last_name.strip()] if p)


# ----------------------------------------------------------------------------- answers

def _load_cache() -> dict:
    try:
        with open(ANSWERS_CACHE, encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return {}


def _save_cache(cache: dict) -> None:
    try:
        with open(ANSWERS_CACHE, "w", encoding="utf-8") as f:
            json.dump(cache, f, indent=2, ensure_ascii=False)
    except Exception as e:
        print_lg("Couldn't save answers cache", e)


def _key(label: str) -> str:
    return re.sub(r"[^a-z0-9 ]+", "", label.lower()).strip()


def _money(value: int, label: str) -> str:
    l = label.lower()
    if "lakh" in l or "lpa" in l: return str(round(value / 100000, 2))
    if "month" in l: return str(round(value / 12))
    return str(value)


def rule_answer(label: str, kind: str) -> str | None:
    '''Deterministic answers from config/*.py. None = no rule.'''
    l = label.lower()
    if "email" in l: return None                                   # prefilled selects
    if "country code" in l: return None
    if "phone" in l or "mobile" in l: return phone_number
    if "first name" in l: return first_name
    if "last name" in l or "surname" in l: return last_name
    if "full name" in l or "legal name" in l or "signature" in l or l.strip() in ("name", "your name"): return full_name
    if "linkedin" in l and ("url" in l or "profile" in l or "link" in l): return linkedIn
    if any(w in l for w in ["website", "portfolio", "github", "blog"]): return website
    if "headline" in l: return linkedin_headline
    if "summary" in l and kind == "textarea": return linkedin_summary
    if "cover letter" in l and kind == "textarea": return cover_letter or None
    if "notice" in l:
        if "month" in l: return str(int(notice_period) // 30)
        if "week" in l: return str(int(notice_period) // 7)
        return str(notice_period)
    if any(w in l for w in ["salary", "compensation", "ctc", "remuneration"]) or ("pay" in l and "expect" in l):
        if any(w in l for w in ["current", "present", "last drawn"]): return _money(int(current_ctc), l)
        return _money(int(desired_salary), l)
    if "sponsorship" in l or ("visa" in l and "require" in l): return require_visa
    if "gender" in l: return gender or None
    if "disability" in l: return disability_status or None
    if "veteran" in l: return veteran_status or None
    if "ethnicity" in l or "race" in l: return ethnicity or None
    if "citizenship" in l and "u.s" in l: return us_citizenship or None
    if "street" in l or "address line" in l: return street
    if "zip" in l or "postal" in l or "pin code" in l or "pincode" in l: return zipcode
    if l.startswith("state") or "province" in l: return state
    if l.startswith("country"): return country
    if "city" in l or ("location" in l and "relocat" not in l): return current_city or None
    if "most recent employer" in l or "current employer" in l or "current company" in l: return recent_employer
    if "scale of 1" in l or "1-10" in l: return confidence_level
    if re.search(r"\btotal\b.*\byears\b.*experience|years of (professional |total |overall )?experience\??$|^(total )?experience$", l):
        return years_of_experience
    return None


_profile_text = None


def _profile() -> str:
    global _profile_text
    if _profile_text is None:
        try:
            from modules.resume_tailor import load_master, resume_to_text
            resume = resume_to_text(load_master())
        except Exception:
            resume = ""
        _profile_text = f"""Name: {full_name}. Phone: {phone_number}. Location: {current_city or state + ', ' + country}.
Total experience: {years_of_experience} years. Current employer: {recent_employer}. Notice period: {notice_period} days.
Current CTC: {current_ctc}. Expected CTC: {desired_salary}. Needs visa sponsorship: {require_visa}. Country: {country}.
LinkedIn: {linkedIn}. Website: {website}. Has a Master's degree: {'Yes' if did_masters else 'No'} (see EDUCATION in resume).
RESUME:
{resume}"""
    return _profile_text


def ai_answer(label: str, kind: str, options: list[str] | None, job_description: str) -> str | None:
    try:
        from modules.resume_tailor import _chat_json
    except Exception:
        return None
    opts = f"\nOPTIONS (answer must be exactly one of these): {json.dumps(options)}" if options else ""
    numeric = "\nThe field is numeric: answer with a number only." if kind == "number" else ""
    system = "You fill job application forms for a candidate. Be truthful. Return JSON only."
    user = f"""Answer the application question for the candidate below.
Rules:
- Use ONLY facts from the CANDIDATE PROFILE. Never claim a skill, degree, certification or experience that isn't there.
- "How many years of experience with X": if X is in the resume, estimate conservatively from the roles that used it
  (max = total experience); if X is not in the resume answer 0.
- Yes/No about having a skill/qualification: "Yes" only if the profile supports it, otherwise "No".
- Yes/No about willingness (relocate, commute, on-site, shifts, start date, background check): answer "Yes".
- Authorized to work in {country}: Yes. Needs visa sponsorship for other countries: {require_visa}.
- Short text answers: one short phrase/number. Paragraph questions (kind=textarea): 2-4 sentences, first person.
{numeric}{opts}
Return {{"answer": "..."}}

QUESTION ({kind}): {label}
CANDIDATE PROFILE:
{_profile()}
JOB DESCRIPTION (context):
{(job_description or '')[:4000]}"""
    try:
        ans = _chat_json(system, user).get("answer")
        return str(ans).strip() if ans is not None else None
    except Exception as e:
        print_lg("AI answer failed:", e)
        return None


def get_answer(label: str, kind: str, options: list[str] | None, job_description: str, cache: dict,
               use_cache: bool = True, ask: bool = False, note: str = "") -> tuple[str | None, str]:
    '''
    Returns (answer, source). Order: config/*.py rules -> saved answers -> (ask you, AI suggestion prefilled) -> AI.
    Answers you give (and AI answers) are saved in config/answers_cache.json and reused next time.
    '''
    ans = rule_answer(label, kind)
    if ans not in (None, ""):
        return str(ans), "config"
    k = _key(label)
    if use_cache and k in cache and (not options or _match_option(cache[k], options)):
        return (_match_option(cache[k], options) if options else cache[k]), "saved"
    suggestion = ai_answer(label, kind, options, job_description)
    if options and suggestion:
        suggestion = _match_option(suggestion, options) or suggestion
    if ask and not run_in_background:
        from modules.dialogs import ask_text, ask_choice
        q = label + (f"\n\nLinkedIn says: {note}" if note else "")
        user = ask_choice(q, options, suggestion) if options else ask_text(q, suggestion or "")
        if user not in (None, ""):
            cache[k] = user
            _save_cache(cache)
            return user, "you"
    if suggestion not in (None, ""):
        cache[k] = suggestion
        return suggestion, "ai"
    return None, "none"


def _match_option(answer: str, options: list[str]) -> str | None:
    a = answer.strip().lower()
    for o in options:
        if o.strip().lower() == a: return o
    phrases = {"decline": ["decline", "not wish", "don't wish", "prefer not", "not want"],
               "yes": ["yes", "agree", "i do", "i have", "i am"], "no": ["no", "disagree", "i don't", "i do not", "i am not"]}
    for o in options:
        ol = o.strip().lower()
        if a in phrases and any(ol.startswith(p) for p in phrases[a]): return o
    for o in options:
        ol = o.strip().lower()
        if a and (a in ol or ol in a): return o
    return None


# ----------------------------------------------------------------------------- DOM helpers

def find_dialog(driver, timeout: float = 8):
    end = time.time() + timeout
    while time.time() < end:
        found = driver.find_elements(By.XPATH, DIALOG_XPATH)
        if found: return found[0]
        time.sleep(0.5)
    return None


def _text(driver, el) -> str:
    try:
        return re.sub(r"\s+", " ", driver.execute_script("return arguments[0].innerText;", el) or "").strip()
    except Exception:
        return ""


def _clean_label(t: str) -> str:
    return re.sub(r"\s*\*\s*$", "", t).strip()


def _progress(driver, dialog) -> str:
    els = dialog.find_elements(By.XPATH, ".//p[@componentkey='sduiA11y_screenStart']")
    heading = dialog.find_elements(By.XPATH, ".//*[@data-testid='lazy-column']//p[1]")
    marker = " | ".join(t for t in [_text(driver, els[0]) if els else "", _text(driver, heading[0]) if heading else ""] if t)
    return marker or _text(driver, dialog)[:300]


def _click(driver, el):
    try:
        driver.execute_script("arguments[0].scrollIntoView({block:'center'});", el)
        el.click()
    except Exception:
        driver.execute_script("arguments[0].click();", el)


def _has_errors(driver, dialog) -> list[str]:
    errs = dialog.find_elements(By.XPATH, ".//*[@role='alert' or contains(@id,'-error') or contains(@class,'error')][normalize-space()]")
    return [t for t in (_text(driver, e) for e in errs) if t and "notification" not in t.lower()]


# ----------------------------------------------------------------------------- page filling

_JS_QUESTION = """
const el = arguments[0];
const clean = t => (t || '').replace(/\s+/g, ' ').trim();
if (el.getAttribute('aria-label')) return clean(el.getAttribute('aria-label'));
if (el.id) { const l = document.querySelector('label[for="' + CSS.escape(el.id) + '"]'); if (l && clean(l.innerText)) return clean(l.innerText); }
const fs = el.closest('fieldset'); if (fs) { const lg = fs.querySelector('legend'); if (lg && clean(lg.innerText)) return clean(lg.innerText); }
const box = el.closest('[componentkey^="easyApplyFieldFocus"]');
if (box) { const p = box.querySelector('p, label, legend, h3'); if (p && clean(p.innerText)) return clean(p.innerText); }
let n = (fs || el); for (let i = 0; i < 6 && n; i++) { let s = n.previousElementSibling;
  while (s) { if (clean(s.innerText)) return clean(s.innerText); s = s.previousElementSibling; } n = n.parentElement; }
return '';
"""

_JS_OPTION = """
const inp = arguments[0];
const clean = t => (t || '').replace(/\s+/g, ' ').trim();
if (inp.id) { const l = document.querySelector('label[for="' + CSS.escape(inp.id) + '"]'); if (l && clean(l.innerText)) return clean(l.innerText); }
let n = inp;
for (let d = 0; d < 4 && n && n.tagName !== 'FIELDSET'; d++) {
  let s = n.nextElementSibling;
  while (s) { if (clean(s.innerText)) return clean(s.innerText); s = s.nextElementSibling; }
  n = n.parentElement;
}
return inp.value || '';
"""

_JS_FIELD_ERROR = """
const box = arguments[0].closest('[componentkey^="easyApplyFieldFocus"]') || arguments[0].closest('fieldset') || arguments[0].parentElement;
if (!box) return '';
const t = (box.innerText || '');
const m = t.match(/(Invalid input[^\\n]*|Please [^\\n]*|Enter a [^\\n]*|Enter an [^\\n]*|[^\\n]*(required|must be|between|whole number|decimal)[^\\n]*)/i);
return m ? m[0].trim() : '';
"""


def _question(driver, el) -> str:
    try: return _clean_label(driver.execute_script(_JS_QUESTION, el) or "")
    except Exception: return ""


def _field_error(driver, el) -> str:
    try: return driver.execute_script(_JS_FIELD_ERROR, el) or ""
    except Exception: return ""


def _type(driver, el, value: str) -> None:
    try: el.clear()
    except Exception: pass
    el.send_keys(Keys.COMMAND, "a"); el.send_keys(Keys.DELETE)
    el.send_keys(str(value))


_JS_HIJACK_FILE_PICKER = """
if (!window.__botFilePatch) {
  window.__botFilePatch = true;
  const orig = HTMLInputElement.prototype.click;
  HTMLInputElement.prototype.click = function () {
    if (this.type === 'file') { this.setAttribute('data-bot-file', '1');
      if (!this.isConnected) { this.style.display = 'none'; document.body.appendChild(this); } return; }
    return orig.apply(this, arguments);
  };
  const origShow = HTMLInputElement.prototype.showPicker;
  if (origShow) HTMLInputElement.prototype.showPicker = function () { if (this.type === 'file') { this.setAttribute('data-bot-file','1'); return; } return origShow.apply(this, arguments); };
}
"""


def upload_resume(driver, dialog, path: str) -> bool:
    '''Upload `path` on the resume step. Never opens the native macOS file picker.'''
    path = os.path.abspath(path)
    def _send(inputs):
        for fi in inputs:
            try:
                fi.send_keys(path)
                return True
            except Exception as e:
                print_lg("Resume upload attempt failed:", e.__class__.__name__)
        return False
    # 1. a file input already in the page (often hidden)
    if _send(driver.find_elements(By.XPATH, "//input[@type='file']")):
        return True
    # 2. click "Upload resume" with the file picker intercepted, then use the captured input
    buttons = dialog.find_elements(By.XPATH, ".//button[contains(translate(normalize-space(.),'UPLOADRESUMÉ','uploadresumé'),'upload')] | .//*[@role='button'][contains(translate(normalize-space(.),'UPLOAD','upload'),'upload')] | .//label[contains(translate(normalize-space(.),'UPLOAD','upload'),'upload')]")
    if buttons:
        driver.execute_script(_JS_HIJACK_FILE_PICKER)
        _click(driver, buttons[0])
        time.sleep(1.5)
        if _send(driver.find_elements(By.XPATH, "//input[@data-bot-file='1'] | //input[@type='file']")):
            return True
    return False


def fill_page(driver, dialog, ctx: dict, retry: bool = False) -> None:
    '''Fill every field on the current page. On `retry`, re-answer only fields LinkedIn marked invalid / left empty.'''
    cache, jd, ask = ctx["cache"], ctx["job_description"], ctx.get("ask", False)
    page_text = _text(driver, dialog).lower()

    # 1. Resume step
    if ctx.get("resume_path") and not ctx.get("uploaded") and ("resume" in page_text or "résumé" in page_text or "cv" in page_text.split()):
        if upload_resume(driver, dialog, ctx["resume_path"]):
            ctx["uploaded"] = True
            print_lg(f"Uploaded tailored resume: {ctx['resume_path']}")
            time.sleep(3)
            dialog = find_dialog(driver, 5) or dialog
        elif not ctx.get("resume_dumped"):
            ctx["resume_dumped"] = True
            print_lg("Couldn't find a way to upload the resume on this step - LinkedIn will use the resume already selected.")
            if ctx.get("dump"): ctx["dump"]("resume_step")

    # 2. Radio groups (grouped by name) and checkbox groups
    groups = {}
    for inp in dialog.find_elements(By.XPATH, ".//input[@type='radio' or @type='checkbox']"):
        try: groups.setdefault((inp.get_attribute("type"), inp.get_attribute("name") or inp.get_attribute("id")), []).append(inp)
        except StaleElementReferenceException: pass
    for (itype, _), inputs in groups.items():
        try:
            question = _question(driver, inputs[0])
            labels = [driver.execute_script(_JS_OPTION, i) for i in inputs]
            ql = question.lower()
            if itype == "checkbox" and len(inputs) == 1:
                want = follow_companies if "follow" in (ql + " " + labels[0].lower()) else True   # "I agree..." boxes
                if inputs[0].is_selected() != want: _click(driver, inputs[0])
                continue
            if "follow" in ql: continue
            err = _field_error(driver, inputs[0]) if retry else ""
            ans, src = get_answer(question, itype, labels, jd, cache, use_cache=not (retry and err), ask=ask, note=err)
            choice = _match_option(ans or "", labels)
            idx = labels.index(choice) if choice in labels else 0
            if not inputs[idx].is_selected(): _click(driver, inputs[idx])
            ctx["questions"].add((question, labels[idx], itype, src))
        except StaleElementReferenceException:
            continue

    # 3. selects / text inputs / textareas
    for el in dialog.find_elements(By.XPATH, ".//select | .//textarea | .//input[not(@type) or @type='text' or @type='tel' or @type='number' or @type='email' or @type='url' or @type='date']"):
        try:
            if not el.is_enabled(): continue
            question = _question(driver, el)
            if not question: continue
            err = _field_error(driver, el) if retry else ""
            tag = el.tag_name.lower()
            if tag == "select":
                sel = Select(el)
                current = sel.first_selected_option.get_attribute("value") if sel.all_selected_options else ""
                if current and not err: continue
                options = [o.text.strip() for o in sel.options if o.get_attribute("value")]
                ans, src = get_answer(question, "select", options, jd, cache, use_cache=not err, ask=ask, note=err)
                choice = _match_option(ans or "", options) or (options[0] if options else None)
                if choice:
                    sel.select_by_visible_text(choice)
                    ctx["questions"].add((question, choice, "select", src))
                continue
            if (el.get_attribute("value") or "").strip() and not err: continue
            itype = (el.get_attribute("type") or "").lower()
            kind = "textarea" if tag == "textarea" else ("number" if itype == "number" or "numeric" in (el.get_attribute("inputmode") or "") or "number" in err.lower() or "decimal" in err.lower() else "text")
            ans, src = get_answer(question, kind, None, jd, cache, use_cache=not err, ask=ask, note=err)
            if ans is None:
                ans, src = (years_of_experience if "year" in question.lower() else ""), "fallback"
            if kind == "number" or "whole number" in err.lower():
                m = re.search(r"\d+(\.\d+)?", str(ans)); ans = m.group(0) if m else "0"
                if "whole number" in err.lower(): ans = str(int(float(ans)))
            _type(driver, el, ans)
            if (el.get_attribute("role") or "") == "combobox" or (el.get_attribute("aria-autocomplete") or ""):
                time.sleep(1.5); el.send_keys(Keys.ARROW_DOWN); el.send_keys(Keys.ENTER)
            ctx["questions"].add((question, str(ans)[:80], kind, src))
        except StaleElementReferenceException:
            continue
    _save_cache(cache)


# ----------------------------------------------------------------------------- flow

def _footer_button(driver, dialog):
    btns = dialog.find_elements(By.XPATH, ".//footer//button | .//button[@type='submit']")
    by_text = {}
    for b in btns:
        t = (_text(driver, b) or b.get_attribute("aria-label") or "").strip().lower()
        if t: by_text[t] = b
    for want in ["submit application", "submit", "review", "next", "continue"]:
        for t, b in by_text.items():
            if t.startswith(want): return want, b
    return None, None


def wait_ready(driver, timeout: float = 20):
    '''Wait until the dialog has finished loading (spinner gone, a Next/Review/Submit button present).
    Returns (dialog, action, button) or (dialog_or_None, None, None) on timeout.'''
    end = time.time() + timeout
    dialog = None
    while time.time() < end:
        dialog = find_dialog(driver, 1)
        if dialog is None:
            time.sleep(0.5); continue
        action, button = _footer_button(driver, dialog)
        if button is not None:
            time.sleep(0.8)          # let the fields finish rendering
            return dialog, action, button
        time.sleep(0.5)
    return dialog, None, None


def discard(driver) -> None:
    '''Close the Easy Apply dialog without submitting.'''
    for xp in ["//dialog[@open]//button[@data-dialog-dismiss or @aria-label='Dismiss']"]:
        for b in driver.find_elements(By.XPATH, xp):
            try: _click(driver, b); break
            except Exception: pass
    time.sleep(1.5)
    for b in driver.find_elements(By.XPATH, "//dialog[@open]//button[normalize-space()='Discard'] | //button[normalize-space()='Discard']"):
        try: _click(driver, b); break
        except Exception: pass
    time.sleep(1)


def apply(driver, resume_path: str | None, job_description: str, confirm=None, alert=None, dump=None) -> tuple[bool, str, set, bool]:
    '''
    Run the whole Easy Apply dialog. Returns (submitted, reason, questions, uploaded).
    `confirm(text, title, buttons)` / `alert(text, title, button)` are the bot's dialog functions.
    '''
    global pause_before_submit
    ctx = {"cache": _load_cache(), "job_description": job_description, "resume_path": resume_path,
           "uploaded": False, "questions": set(), "ask": ask_new_questions and not run_in_background, "dump": dump}
    dialog, _, _ = wait_ready(driver)
    if dialog is None:
        return False, "Easy Apply dialog not found", ctx["questions"], False

    same_page_count = 0
    last_progress = None
    for step in range(20):
        dialog, _, ready_button = wait_ready(driver)
        if dialog is None:
            return False, "Dialog closed unexpectedly", ctx["questions"], ctx["uploaded"]
        if ready_button is None:
            return False, "Dialog didn't finish loading (no Next/Review/Submit button after 20s)", ctx["questions"], ctx["uploaded"]
        progress = _progress(driver, dialog)
        same_page_count = same_page_count + 1 if progress == last_progress else 0
        last_progress = progress

        fill_page(driver, dialog, ctx, retry=same_page_count >= 1)
        if same_page_count >= 3:
            errs = _has_errors(driver, dialog)
            if pause_at_failed_question and not run_in_background and alert:
                alert(f"Couldn't complete this page automatically.\nErrors: {errs[:3]}\n\nFix the fields in the browser, then click Continue.\nDON'T click Next/Review/Submit yourself.",
                      "Help needed", "Continue")
                same_page_count = 0
                continue
            return False, f"Stuck on a page: {errs[:3] or progress}", ctx["questions"], ctx["uploaded"]

        action, button = _footer_button(driver, dialog)
        if button is None:
            return False, "No Next/Review/Submit button", ctx["questions"], ctx["uploaded"]

        if action.startswith("submit"):
            if pause_before_submit and not run_in_background and confirm:
                decision = confirm("Please review the application in the browser.\nDON'T click Submit yourself.",
                                   "Confirm application", ["Disable Pause", "Discard Application", "Submit Application"])
                if decision == "Discard Application":
                    return False, "Discarded by user", ctx["questions"], ctx["uploaded"]
                if decision == "Disable Pause":
                    pause_before_submit = False
            _click(driver, button)
            # success = dialog gone, or a confirmation screen
            end = time.time() + 15
            while time.time() < end:
                d = find_dialog(driver, 1)
                txt = _text(driver, d).lower() if d is not None else ""
                if d is None or any(w in txt for w in ["application was sent", "application sent", "applied", "submitted"]):
                    for b in driver.find_elements(By.XPATH, "//dialog[@open]//button[normalize-space()='Done' or @data-dialog-dismiss or @aria-label='Dismiss']"):
                        try: _click(driver, b); break
                        except Exception: pass
                    return True, "Submitted", ctx["questions"], ctx["uploaded"]
                time.sleep(1)
            return False, "Clicked submit but no confirmation", ctx["questions"], ctx["uploaded"]

        _click(driver, button)
        time.sleep(2)

    return False, "Too many steps", ctx["questions"], ctx["uploaded"]
