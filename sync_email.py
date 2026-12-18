# Author:     Aditi
# GitHub:     https://github.com/aditisinghaditi/auto_job_applier
# Copyright (C) 2026 Aditi
# License:    GNU Affero General Public License v3.0 (part of a fork of
#             https://github.com/GodsScion/Auto_job_applier_linkedIn)

'''
Update application statuses from your email replies.

  python sync_email.py              # new emails since the last sync (first run: email_lookback_days)
  python sync_email.py --days 120   # re-scan a longer window
  python sync_email.py --dry-run    # show what would change, save nothing
  python sync_email.py --no-ai      # rules only, never send email text to the AI
'''
import argparse

from modules.email_tracker import sync

p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
p.add_argument("--days", type=int)
p.add_argument("--dry-run", action="store_true")
p.add_argument("--no-ai", action="store_true")
a = p.parse_args()
try:
    r = sync(days=a.days, use_ai=False if a.no_ai else None, dry_run=a.dry_run)
except RuntimeError as e:
    raise SystemExit(str(e))
if "error" in r:
    raise SystemExit(r["error"])
print(f"\nChecked {r['checked']} emails, matched {r['matched']} to applications, {r['changed']} status changes"
      f"{' (dry run, nothing saved)' if a.dry_run else ''}.")
for c in r["changes"]:
    print(f"  {c['company']} | {c['title'][:50]}: {c['from']} -> {c['to']}")
