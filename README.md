# Quick start: JD-tailored ATS resume + auto-apply

Flow per job: LinkedIn search -> read JD -> AI tailors your resume to the JD (ATS keyword score shown) -> PDF uploaded in Easy Apply -> questions answered -> submitted.

1. `python3 -m venv venv && source venv/bin/activate && pip install -r requirements.txt`
2. `python setup_config.py`: creates your private config files from `config/examples/`. These files (`secrets.py`, `personals.py`, `questions.py`, `master_resume.json`) and your saved answers are git-ignored and never committed.
3. Edit **`config/master_resume.json`**. It's the only source of resume facts, so the AI can rephrase and reorder but never invent anything. Add true skills and bullets here to raise scores.
4. `config/secrets.py`: LinkedIn login + `llm_api_key` / `llm_model` (used for tailoring).
5. `config/settings.py` -> *ATS RESUME TAILORING*: `tailor_resume_per_job`, `ats_target_score`, `min_ats_score_to_apply`.
6. `config/search.py` (what to search), `config/questions.py` (form answers, `pause_before_submit`).
7. Try tailoring offline first: `python tailor_resume.py --jd-file jd.txt --title "ML Engineer" --company Acme`
8. Run the bot: `python runAiBot.py`. Tailored PDFs and their score reports go to `all resumes/tailored/`, and the application log goes to `all excels/`.

---

# LinkedIn AI Auto Job Applier 🤖
This is an web scraping bot that automates the process of job applications on LinkedIn. It searches for jobs relevant to you, answers all questions in application form, customizes your resume based on the collected job information, such as skills required, description, about company, etc. and applies to the job. Can apply 100+ jobs in less than 1 hour. 
