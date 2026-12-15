# Author:     Aditi
# GitHub:     https://github.com/aditisinghaditi/auto_job_applier
# Copyright (C) 2026 Aditi
# License:    GNU Affero General Public License v3.0 (part of a fork of
#             https://github.com/GodsScion/Auto_job_applier_linkedIn)

'''
Generate an ATS-tailored resume for one job description, without opening LinkedIn.

  python tailor_resume.py --jd-file jd.txt --title "ML Engineer" --company "Acme"
  pbpaste | python tailor_resume.py --title "ML Engineer" --company "Acme"
  python tailor_resume.py --score-only --jd-file jd.txt      # just show how the master resume scores
'''
import argparse
import sys

from modules import resume_tailor as rt


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--jd-file", help="text file with the job description (default: read stdin)")
    ap.add_argument("--title", default="")
    ap.add_argument("--company", default="")
    ap.add_argument("--target", type=int, default=80, help="target ATS score (0-100)")
    ap.add_argument("--score-only", action="store_true")
    a = ap.parse_args()

    jd = open(a.jd_file, encoding="utf-8").read() if a.jd_file else sys.stdin.read()
    if len(jd.strip()) < 50:
        sys.exit("Job description is empty or too short.")

    if a.score_only:
        kw = rt.extract_keywords(jd, a.title)
        rep = rt.ats_score(rt.load_master(), kw)
        print(f"Master resume ATS score: {rep['score']}\nmatched: {rep['matched']}\nmissing: {rep['missing']}")
        return

    path, rep = rt.generate_for_job(jd, a.title, a.company, target_score=a.target)
    print(f"\nATS score: {rep['base_score']} (master) -> {rep['score']} (tailored)")
    print(f"matched : {rep['matched']}")
    print(f"missing : {rep['missing']}   <- genuine gaps (not in config/master_resume.json); add them there only if true")
    print(f"PDF     : {path}")


if __name__ == "__main__":
    main()
