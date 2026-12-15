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

---

## Credits & License

This project is a fork of [Auto_job_applier_linkedIn](https://github.com/GodsScion/Auto_job_applier_linkedIn) by Sai Vignesh Golla and its contributors.
The JD-tailored ATS resume generation, the Easy Apply support for LinkedIn's 2026 interface, and the related changes in this fork are by Aditi ([aditisinghaditi](https://github.com/aditisinghaditi)).

Copyright (C) 2024 Sai Vignesh Golla  
Modifications Copyright (C) 2026 Aditi

This program is free software: you can redistribute it and/or modify it under the terms of the GNU Affero General Public License as published by the Free Software Foundation, either version 3 of the License, or (at your option) any later version.

This program is distributed in the hope that it will be useful, but WITHOUT ANY WARRANTY; without even the implied warranty of MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE. See the GNU Affero General Public License for more details.

You should have received a copy of the GNU Affero General Public License along with this program (see [LICENSE](LICENSE)). If not, see <https://www.gnu.org/licenses/>.

### Disclaimer (from the original project)

**This program is for educational purposes only. By downloading, using, copying, replicating, or interacting with this program or its code, you acknowledge and agree to abide by all the Terms, Conditions, Policies, and Licenses mentioned, which are subject to modification without prior notice. The responsibility of staying informed of any changes or updates bears upon yourself. For the latest Terms & Conditions, Licenses, or Policies, please refer to [Auto Job Applier](https://github.com/GodsScion/Auto_job_applier_linkedIn). Additionally, kindly adhere to and comply with LinkedIn's terms of service and policies pertaining to web scraping. Usage is at your own risk. The creators and contributors of this program emphasize that they bear no responsibility or liability for any misuse, damages, or legal consequences resulting from its usage.**

