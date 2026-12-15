# Author:     Aditi
# GitHub:     https://github.com/aditisinghaditi/auto_job_applier
# Copyright (C) 2026 Aditi
# License:    GNU Affero General Public License v3.0 (part of a fork of
#             https://github.com/GodsScion/Auto_job_applier_linkedIn)

'''
First-time setup: copies the config templates into place (never overwrites existing files).

    python setup_config.py

Then fill in config/personals.py, config/questions.py, config/secrets.py and config/master_resume.json.
Those files are in .gitignore - they hold your credentials and personal data and are never committed.
'''
import os
import shutil

PAIRS = [
    ("config/examples/personals.example.py", "config/personals.py"),
    ("config/examples/questions.example.py", "config/questions.py"),
    ("config/examples/secrets.example.py", "config/secrets.py"),
    ("config/examples/master_resume.example.json", "config/master_resume.json"),
]

for src, dst in PAIRS:
    if os.path.exists(dst):
        print(f"exists, kept : {dst}")
    else:
        shutil.copy(src, dst)
        print(f"created      : {dst}  <- fill this in")
