"""$0 check, no model: a file that cannot be read inside a folder that can (a reader's point, 2026-12-22). What does Grep
return, and does the shipped hook name the file? Same fake `rg` and canned API as partial_grep_check.py.

    python3 -I scripts/dev/locked_file_check.py

docs/usage.md is chmod 000, every folder is open. Before the hook checked files it said nothing here
(evidence/raw-logs/locked-file-check-2026-12-22.log :11-:13); now both known hits want a note.
"""
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import partial_grep_check as p  # noqa: E402

build = p.b31_run.build
LOCK = [True]


def build_with_locked_file(root, readme, locked=True, shape=None):
    build(root, readme, locked, shape)
    if LOCK[0]:
        os.chmod(root / "docs" / "usage.md", 0)


p.b31_run.build = build_with_locked_file
BAL = dict(p.CONTENT, pattern="balance")  # only in docs/usage.md
CASES = [  # file locked?, then partial_grep_check's columns: usage.md in result, notes/ in result, hook note, rg exit
    (True, ("known hit: other files match, docs/usage.md locked", p.FILES, False, False, True, True, "2")),
    (True, ("known hit: only the locked docs/usage.md matches", BAL, False, False, False, True, "2")),
    (False, ("close clean: only docs/usage.md matches, unlocked", BAL, False, True, False, False, "0")),
]

if __name__ == "__main__":
    ok = 0
    for LOCK[0], case in CASES:
        good, text = p.run_case(case)
        ok += good
        print(text, end="")
    print(f"LOCKED FILE CHECKS {ok} of {len(CASES)} as planned")
    sys.exit(0 if ok == len(CASES) else 1)
