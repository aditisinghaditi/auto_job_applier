# Author:     Aditi
# GitHub:     https://github.com/aditisinghaditi/auto_job_applier
# Copyright (C) 2026 Aditi
# License:    GNU Affero General Public License v3.0 (part of a fork of
#             https://github.com/GodsScion/Auto_job_applier_linkedIn)

'''
JD -> ATS-optimised resume.

Pipeline for one job:
  1. extract_keywords(jd)          LLM pulls the hard skills / tools / role keywords an ATS would match on
  2. tailor(master, jd, keywords)  LLM rewrites summary, re-orders skills, rephrases + re-orders bullets,
                                   using ONLY facts present in config/master_resume.json
  3. guard                         drops any skill the model added that is not in the master resume
  4. ats_score(resume, keywords)   deterministic keyword-coverage score (0-100); one more revision pass
                                   if below `ats_target_score`
  5. render_pdf                    single-column, text-based PDF (no tables/images/columns) that ATS parsers read cleanly

Usable standalone:  python tailor_resume.py --jd-file jd.txt --company X --title Y
'''
from __future__ import annotations

import json
import os
import re
from datetime import datetime

MASTER_RESUME_PATH = "config/master_resume.json"
OUTPUT_DIR = "all resumes/tailored"

_client = None


# ----------------------------------------------------------------------------- LLM

def _get_client():
    global _client
    if _client is None:
        from openai import OpenAI
        from config.secrets import llm_api_url, llm_api_key
        key = llm_api_key if llm_api_key and llm_api_key != "not-needed" else "not-needed"
        _client = OpenAI(base_url=llm_api_url, api_key=key)
    return _client


def _chat_json(system: str, user: str) -> dict:
    from config.secrets import llm_model
    kwargs = dict(model=llm_model, messages=[{"role": "system", "content": system}, {"role": "user", "content": user}])
    try:
        resp = _get_client().chat.completions.create(response_format={"type": "json_object"}, **kwargs)
    except Exception as e:
        # Some local / OpenAI-compatible servers don't support response_format
        if "response_format" not in str(e):
            raise
        resp = _get_client().chat.completions.create(**kwargs)
    text = resp.choices[0].message.content or ""
    m = re.search(r"\{.*\}", text, re.S)
    if not m:
        raise ValueError(f"LLM did not return JSON: {text[:300]}")
    return json.loads(m.group(0))


# ----------------------------------------------------------------------------- data helpers

def load_master(path: str = MASTER_RESUME_PATH) -> dict:
    with open(path, encoding="utf-8") as f:
        data = json.load(f)
    data.pop("_comment", None)
    return data


def resume_to_text(r: dict) -> str:
    parts = [r.get("name", ""), r.get("headline", ""), r.get("summary", "")]
    for group, items in (r.get("skills") or {}).items():
        parts.append(f"{group}: {', '.join(items)}")
    parts += r.get("additional_skills", [])
    for sec in ("experience", "projects"):
        for e in r.get(sec, []):
            parts += [e.get("title", ""), e.get("company", ""), e.get("name", "")] + e.get("bullets", [])
    for e in r.get("education", []):
        parts += [e.get("degree", ""), e.get("school", "")]
    parts += r.get("certifications", []) + r.get("achievements", [])
    return "\n".join(p for p in parts if p)


def _norm(s: str) -> str:
    s = s.lower().replace("-", " ").replace("/", " ").replace(".", " ")
    return re.sub(r"\s+", " ", s).strip()


_ALIASES = {
    "golang": ["go"], "go": ["golang"], "k8s": ["kubernetes"], "kubernetes": ["k8s"],
    "postgres": ["postgresql"], "postgresql": ["postgres"], "ci cd": ["cicd", "continuous integration"],
    "large language models": ["llms", "llm"], "llm": ["llms", "large language models"], "llms": ["llm"],
    "retrieval augmented generation": ["rag"], "rag": ["retrieval augmented generation"],
    "ml": ["machine learning"], "machine learning": ["ml"], "ai": ["artificial intelligence"],
    "amazon web services": ["aws"], "aws": ["amazon web services"], "gcp": ["google cloud"],
    "nlp": ["natural language processing"], "natural language processing": ["nlp"],
    "rest": ["rest apis", "restful"], "restful apis": ["rest apis"], "oop": ["object oriented programming"],
}


def _contains(text_norm: str, kw: str) -> bool:
    for k in [_norm(kw)] + _ALIASES.get(_norm(kw), []):
        if k and re.search(r"(?<![a-z0-9])" + re.escape(k) + r"(?![a-z0-9])", text_norm):
            return True
    return False


# ----------------------------------------------------------------------------- ATS scoring

def ats_score(resume: dict, keywords: dict, also_matched: list[str] | None = None) -> dict:
    '''Weighted keyword coverage, the way most ATS rank: must-haves count 3x, nice-to-haves 1x.
    `also_matched`: keywords judged as covered semantically (synonyms) by `semantic_matches`.'''
    also = set(also_matched or [])
    text = _norm(resume_to_text(resume))
    must = [k for k in keywords.get("must_have", []) if k]
    nice = [k for k in keywords.get("nice_to_have", []) if k]
    matched, missing = [], []
    got = total = 0
    for kws, w in ((must, 3), (nice, 1)):
        for k in kws:
            total += w
            if k in also or _contains(text, k):
                got += w
                matched.append(k)
            else:
                missing.append(k)
    title = keywords.get("job_title", "")
    title_hit = bool(title) and (_contains(_norm(resume.get("headline", "")), title) or _contains(text, title))
    score = (got / total * 90 if total else 0) + (10 if title_hit else 0)
    return {"score": round(score), "matched": matched, "missing": missing, "title_match": title_hit}


# ----------------------------------------------------------------------------- LLM steps

def extract_keywords(jd: str, title: str = "") -> dict:
    system = ("You are an ATS (applicant tracking system) keyword analyst. Return JSON only.")
    user = f"""From this job description extract the keywords an ATS would match a resume against.
Return JSON: {{"job_title": str, "must_have": [str], "nice_to_have": [str]}}
- must_have: required hard skills, technologies, tools, methodologies, certifications (max 20)
- nice_to_have: preferred / bonus skills and important domain terms (max 15)
- Use short canonical terms as written in the JD (e.g. "Python", "Kubernetes", "RAG", "CI/CD"). No soft skills like "team player".

Job title on posting: {title}
JOB DESCRIPTION:
\"\"\"{jd[:12000]}\"\"\""""
    kw = _chat_json(system, user)
    kw.setdefault("job_title", title)
    kw["must_have"] = [k for k in kw.get("must_have", []) if isinstance(k, str)][:15]
    kw["nice_to_have"] = [k for k in kw.get("nice_to_have", []) if isinstance(k, str)][:10]
    return kw


def semantic_matches(resume: dict, keywords: list[str]) -> list[str]:
    '''Ask the LLM which still-missing keywords the resume genuinely demonstrates under another name
    (e.g. "LLM APIs" <- "OpenAI API", "AI agents" <- "autonomous developer agent"). Strict: no guessing.'''
    if not keywords:
        return []
    system = "You are a strict ATS / recruiter screening assistant. Return JSON only."
    user = f"""For each KEYWORD decide if the RESUME clearly demonstrates it - the same skill/tool, a common synonym,
or a direct superset (e.g. "LLM APIs" is covered by "OpenAI API"; "AI agents" by "built an autonomous developer agent";
"Continuous Integration" by "GitLab CI/CD"). Do NOT count related-but-different technologies
(e.g. Java is not covered by Python, GCP not by AWS, React not by Django). When unsure, it is NOT covered.
Return {{"covered": [keywords exactly as given]}}

KEYWORDS: {json.dumps(keywords)}
RESUME:
\"\"\"{resume_to_text(resume)}\"\"\""""
    try:
        covered = _chat_json(system, user).get("covered", [])
    except Exception:
        return []
    allowed = set(keywords)
    return [k for k in covered if k in allowed]


_TAILOR_RULES = """STRICT RULES (never break these):
1. TRUTHFULNESS: Use ONLY facts present in MASTER_RESUME. Never invent employers, titles, dates, degrees, certifications,
   projects, numbers or metrics. Never add a skill/tool that does not appear anywhere in MASTER_RESUME.
2. You MAY: rewrite the summary for this role; rephrase bullets using the JD's vocabulary when the underlying fact is the same
   (e.g. master says "pipelines in Snowflake" and JD says "ETL" -> "ETL pipelines into Snowflake");
   reorder bullets/skills so the most relevant come first; move items from additional_skills into skills;
   drop weakly relevant bullets/projects (keep every job in experience, keep at least 1 bullet per job, at least 1 project).
3. Keep the exact same JSON schema as MASTER_RESUME. Keep name, contact, education, dates, companies and titles unchanged.
4. headline: the closest truthful title to the target role (based on the candidate's real roles).
5. Summary 3-4 lines, starts with the headline-type role and years of experience, includes the top JD keywords the candidate truly has.
6. Bullets: strong action verb first, one line or two, keep existing numbers exactly as written.
7. Resume must fit ONE page: summary max 3 lines, max 4 bullets for the current job and 2-3 for older jobs,
   max 2 projects with 2 bullets each, max 6 skill groups, keep bullets to ~1-2 lines."""


def tailor(master: dict, jd: str, keywords: dict, feedback: str = "") -> dict:
    system = "You are an expert resume writer who optimises resumes for ATS while staying 100% truthful. Return JSON only."
    user = f"""{_TAILOR_RULES}

TARGET KEYWORDS: {json.dumps(keywords)}
{feedback}
MASTER_RESUME:
{json.dumps(master, ensure_ascii=False)}

JOB DESCRIPTION:
\"\"\"{jd[:12000]}\"\"\"

Return the tailored resume as JSON with the same schema as MASTER_RESUME."""
    return _chat_json(system, user)


def _guard(tailored: dict, master: dict) -> dict:
    '''Enforce the truthfulness rules in code where it is checkable.'''
    master_text = _norm(resume_to_text(master))
    # fixed facts always come from master
    for k in ("name", "contact", "education", "certifications"):
        if k in master:
            tailored[k] = master[k]
    # skills: drop anything not present in the master resume
    skills = {}
    for group, items in (tailored.get("skills") or {}).items():
        keep = [s for s in items if isinstance(s, str) and _contains(master_text, s)]
        if keep:
            skills[group] = keep
    tailored["skills"] = skills or master.get("skills", {})
    # experience: keep companies/titles/dates from master, matched by order/company
    m_exp = master.get("experience", [])
    t_exp = tailored.get("experience") or []
    fixed = []
    for i, m in enumerate(m_exp):
        t = next((x for x in t_exp if _norm(x.get("company", "")) == _norm(m["company"]) and x.get("dates") == m["dates"]), None)
        if t is None and i < len(t_exp):
            t = t_exp[i]
        bullets = [b for b in (t or {}).get("bullets", []) if isinstance(b, str) and b.strip()] or m["bullets"]
        fixed.append({**m, "bullets": bullets[:4]})
    tailored["experience"] = fixed
    # projects: only ones that exist in master
    m_proj = {_norm(p["name"]): p for p in master.get("projects", [])}
    projs = []
    for p in tailored.get("projects") or []:
        mp = m_proj.get(_norm(p.get("name", "")))
        if mp:
            projs.append({**mp, "bullets": [b for b in p.get("bullets", []) if b] or mp["bullets"]})
    tailored["projects"] = projs[:3] or master.get("projects", [])[:2]
    # numbers: a bullet may not contain a number that the master resume doesn't have
    master_nums = set(re.findall(r"\d+(?:\.\d+)?", resume_to_text(master)))
    for sec in ("experience", "projects"):
        for idx, e in enumerate(tailored[sec]):
            src = next((x for x in master.get(sec, []) if x.get("name", x.get("company")) == e.get("name", e.get("company"))), None)
            clean = []
            for b in e["bullets"]:
                if set(re.findall(r"\d+(?:\.\d+)?", b)) - master_nums:
                    continue  # invented number -> drop bullet
                clean.append(b)
            e["bullets"] = clean or (src or e)["bullets"]
    tailored.pop("additional_skills", None)
    return tailored


def _add_supported_keywords(tailored: dict, master: dict, keywords: dict) -> dict:
    '''Any JD keyword that matches a skill listed in the master resume (incl. additional_skills) but is
    missing from the tailored version gets added under "Core Competencies". Truthful by construction.'''
    pool = [s for items in (master.get("skills") or {}).values() for s in items] + master.get("additional_skills", [])
    text = _norm(resume_to_text(tailored))
    extra = []
    for kw in keywords.get("must_have", []) + keywords.get("nice_to_have", []):
        if not kw or _contains(text, kw):
            continue
        hit = next((s for s in pool if _norm(s) == _norm(kw) or _contains(_norm(s), kw)), None)
        if hit and hit not in extra:
            extra.append(hit)
    if extra:
        skills = tailored.setdefault("skills", {})
        skills["Core Competencies"] = list(dict.fromkeys(skills.get("Core Competencies", []) + extra))
    return tailored


# ----------------------------------------------------------------------------- PDF

def _esc(s: str) -> str:
    return (s or "").replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


_LINK_LABELS = {"linkedin": "LinkedIn", "github": "GitHub", "stackoverflow": "StackOverflow", "website": "Portfolio", "other": None}


def _contact_line(c: dict, link_color: str) -> str:
    """Email / LinkedIn / GitHub / StackOverflow as clickable links (ATS also reads the visible text)."""
    parts = []
    for key in ("email", "phone", "location", "linkedin", "github", "stackoverflow", "website", "other"):
        v = (c or {}).get(key)
        if not v:
            continue
        if key == "email":
            parts.append(f'<a href="mailto:{_esc(v)}" color="{link_color}">{_esc(v)}</a>')
        elif key in ("phone", "location"):
            parts.append(_esc(v))
        else:
            url = v if v.startswith("http") else "https://" + v
            shown = v.replace("https://", "").replace("http://", "").replace("www.", "").rstrip("/")
            parts.append(f'<a href="{_esc(url)}" color="{link_color}">{_esc(shown)}</a>')
    return "  |  ".join(parts)


def _build_pdf(r: dict, path: str, font: float = 9.5, gap: float = 1.0) -> int:
    """Render once; returns the number of pages."""
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import ParagraphStyle
    from reportlab.lib.units import mm
    from reportlab.lib.colors import HexColor
    from reportlab.platypus import SimpleDocTemplate, Paragraph, HRFlowable, Table, TableStyle

    margin = 12 * mm if gap >= 1 else 10 * mm
    doc = SimpleDocTemplate(path, pagesize=A4, leftMargin=margin, rightMargin=margin, topMargin=10 * mm, bottomMargin=9 * mm,
                            title=f"{r.get('name', '')} - Resume", author=r.get("name", ""))
    dark, grey, link = HexColor("#111111"), HexColor("#444444"), "#0a58ca"
    lead = font * 1.28
    name = ParagraphStyle("name", fontName="Helvetica-Bold", fontSize=font + 8.5, leading=font + 11, textColor=dark)
    head = ParagraphStyle("head", fontName="Helvetica", fontSize=font + 1.5, leading=lead + 2, textColor=grey)
    contact = ParagraphStyle("contact", fontName="Helvetica", fontSize=font - 0.5, leading=lead, textColor=grey, spaceBefore=1)
    h2 = ParagraphStyle("h2", fontName="Helvetica-Bold", fontSize=font + 1, leading=lead + 1, spaceBefore=5 * gap, textColor=dark)
    body = ParagraphStyle("body", fontName="Helvetica", fontSize=font, leading=lead, textColor=dark)
    role = ParagraphStyle("role", parent=body, fontName="Helvetica-Bold", spaceBefore=3 * gap)
    right = ParagraphStyle("right", parent=body, alignment=2, textColor=grey, spaceBefore=3 * gap)
    bullet = ParagraphStyle("bullet", parent=body, leftIndent=9, bulletIndent=1)
    width = A4[0] - 2 * margin - 12          # frame has 6pt inner padding on each side

    story = []
    def section(title):
        story.append(Paragraph(title.upper(), h2))
        story.append(HRFlowable(width="100%", thickness=0.5, color=HexColor("#999999"), spaceBefore=1, spaceAfter=2 * gap))

    def heading_row(left_html, right_text):
        t = Table([[Paragraph(left_html, role), Paragraph(_esc(right_text), right)]], colWidths=[width * 0.78, width * 0.22])
        t.setStyle(TableStyle([("LEFTPADDING", (0, 0), (-1, -1), 0), ("RIGHTPADDING", (0, 0), (-1, -1), 0),
                               ("TOPPADDING", (0, 0), (-1, -1), 0), ("BOTTOMPADDING", (0, 0), (-1, -1), 0),
                               ("VALIGN", (0, 0), (-1, -1), "BOTTOM")]))
        story.append(t)

    story += [Paragraph(_esc(r.get("name", "")), name), Paragraph(_esc(r.get("headline", "")), head),
              Paragraph(_contact_line(r.get("contact", {}), link), contact)]

    section("Summary")
    story.append(Paragraph(_esc(r.get("summary", "")), body))

    section("Skills")
    for group, items in (r.get("skills") or {}).items():
        story.append(Paragraph(f"<b>{_esc(group)}:</b> {_esc(', '.join(items))}", body))

    section("Experience")
    for e in r.get("experience", []):
        heading_row(f"{_esc(e['title'])} <font color='#444444'>| {_esc(e['company'])}</font>", e.get("dates", ""))
        for b in e.get("bullets", []):
            story.append(Paragraph(_esc(b), bullet, bulletText="•"))

    if r.get("projects"):
        section("Projects")
        for p in r["projects"]:
            heading_row(_esc(p["name"]), p.get("dates", ""))
            for b in p.get("bullets", []):
                story.append(Paragraph(_esc(b), bullet, bulletText="•"))

    section("Education")
    for e in r.get("education", []):
        heading_row(f"{_esc(e['degree'])} <font color='#444444'>| {_esc(e['school'])}</font>", e.get("dates", ""))
        if e.get("details"):
            story.append(Paragraph(_esc(e["details"]), body))

    if r.get("certifications"):
        section("Certifications")
        story.append(Paragraph(_esc("  •  ".join(r["certifications"])), body))
    if r.get("achievements"):
        section("Achievements")
        story.append(Paragraph(_esc("  •  ".join(r["achievements"])), body))

    doc.build(story)
    return doc.page


def _shrink_steps(r: dict):
    """Yield (resume, font, gap) variants, each a bit more compact, most relevant content kept longest
    (tailoring already orders skills/bullets/projects by relevance)."""
    import copy
    r = copy.deepcopy(r)
    yield r, 9.5, 1.0
    yield r, 9.0, 0.8
    r.pop("achievements", None);                                   yield r, 9.0, 0.8
    if len(r.get("projects", [])) > 2: r["projects"] = r["projects"][:2]; yield r, 9.0, 0.8
    for p in r.get("projects", []): p["bullets"] = p["bullets"][:2]
    yield r, 9.0, 0.7
    exp = r.get("experience", [])
    for i, e in enumerate(exp):                                    # current role keeps 4, older roles 2
        e["bullets"] = e["bullets"][:4 if i == 0 else 2]
    yield r, 8.8, 0.7
    if len(r.get("projects", [])) > 1: r["projects"] = r["projects"][:1]; yield r, 8.8, 0.7
    for i, e in enumerate(exp):
        e["bullets"] = e["bullets"][:3 if i == 0 else 2]
    yield r, 8.5, 0.6
    for i, e in enumerate(exp):
        e["bullets"] = e["bullets"][:3 if i == 0 else 1]
    yield r, 8.5, 0.5


def render_pdf(r: dict, path: str, max_pages: int = 1) -> str:
    """Render the resume, shrinking it step by step until it fits on `max_pages` page(s)."""
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    pages = None
    for variant, font, gap in _shrink_steps(r):
        pages = _build_pdf(variant, path, font, gap)
        if pages <= max_pages:
            return path
    print(f"[ATS] Warning: resume still {pages} pages after all compaction steps: {path}")
    return path


# ----------------------------------------------------------------------------- orchestration

def _slug(s: str) -> str:
    return re.sub(r"[^A-Za-z0-9]+", "_", s or "").strip("_")[:40] or "job"


def generate_for_job(jd: str, title: str = "", company: str = "", job_id: str = "",
                     target_score: int = 80, max_rounds: int = 2, log=print) -> tuple[str, dict]:
    '''
    Returns (pdf_path, report). report = {"score", "matched", "missing", "base_score", "keywords"}.
    Reuses an existing PDF for the same job_id. Raises on LLM failure (caller should fall back to default resume).
    '''
    os.makedirs(OUTPUT_DIR, exist_ok=True)
    stem = f"{_slug(company)}_{_slug(title)}_{job_id or datetime.now().strftime('%Y%m%d%H%M%S')}"
    pdf_path = os.path.join(OUTPUT_DIR, stem + ".pdf")
    json_path = os.path.join(OUTPUT_DIR, stem + ".json")
    if job_id and os.path.exists(json_path):
        with open(json_path, encoding="utf-8") as f:
            saved = json.load(f)
        saved["resume"]["contact"] = load_master().get("contact", saved["resume"].get("contact"))
        render_pdf(saved["resume"], pdf_path)           # re-render with the current format
        return pdf_path, saved["report"]

    master = load_master()
    keywords = extract_keywords(jd, title)
    base = ats_score(master, keywords)
    log(f"[ATS] master resume score for '{title}' @ {company}: {base['score']}")

    best, best_rep, feedback = None, None, ""
    for rnd in range(max_rounds):
        cand = _add_supported_keywords(_guard(tailor(master, jd, keywords, feedback), master), master, keywords)
        rep = ats_score(cand, keywords)
        log(f"[ATS] tailored round {rnd + 1}: {rep['score']}  missing: {rep['missing'][:10]}")
        if best_rep is None or rep["score"] > best_rep["score"]:
            best, best_rep = cand, rep
        if rep["score"] >= target_score:
            break
        # Only push for keywords the candidate genuinely has somewhere in the master resume
        master_text = _norm(resume_to_text(master))
        supported = [k for k in rep["missing"] if _contains(master_text, k)]
        if not supported:
            break  # the remaining gaps are real gaps; don't fabricate
        feedback = ("PREVIOUS ATTEMPT MISSED these keywords that ARE supported by the master resume - make sure each appears "
                    f"naturally (skills section and/or a relevant bullet): {supported}\n")

    # final scores: add keywords demonstrated under a different name (one LLM call each)
    base = ats_score(master, keywords, semantic_matches(master, base["missing"]))
    best_rep = ats_score(best, keywords, semantic_matches(best, best_rep["missing"]))
    log(f"[ATS] final (incl. synonyms): master {base['score']} -> tailored {best_rep['score']}")
    best_rep.update(base_score=base["score"], keywords=keywords)
    render_pdf(best, pdf_path)
    with open(json_path, "w", encoding="utf-8") as f:
        json.dump({"job": {"title": title, "company": company, "job_id": job_id}, "report": best_rep, "resume": best}, f, indent=2, ensure_ascii=False)
    return pdf_path, best_rep
