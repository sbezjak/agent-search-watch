"""scripts/search-skip-note.py, a PostToolUse hook on Grep/Glob that says which folders a search could not open and
which files Grep could not read.

Made-up temp folders only. Known hit: a locked folder (chmod 000, or an ACL on Windows) inside the searched path -> one note naming it.
Close clean: the same folder unlocked -> no output. Also: a true 0 with nothing locked -> quiet; the cap hit -> the
note says the check stopped early; other tools, a file path, broken input -> quiet, exit 0 (it never blocks)."""

import importlib.util
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
HOOK = str(ROOT / "scripts" / "search-skip-note.py")


def run(event, env_extra=None, raw=None):
    env = {k: v for k, v in os.environ.items() if not k.startswith("SKIP_NOTE_")}
    env.update(env_extra or {})
    stdin = raw if raw is not None else json.dumps(event)
    return subprocess.run([sys.executable, "-I", HOOK], input=stdin, capture_output=True, text=True, env=env, timeout=60)


def note(p):
    """The additionalContext string, or None when the hook printed nothing."""
    if p.stdout.strip() == "":
        return None
    out = json.loads(p.stdout)
    hso = out["hookSpecificOutput"]
    assert hso["hookEventName"] == "PostToolUse", hso
    return hso["additionalContext"]


class Folder(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.repo = os.path.join(self.tmp, "repo")
        os.makedirs(os.path.join(self.repo, "docs"))
        os.makedirs(os.path.join(self.repo, "notes"))
        Path(self.repo, "docs", "open.md").write_text("made-up open file\n")
        Path(self.repo, "notes", "db.md").write_text("made-up: the database is madeupdb\n")
        self.locked = []

    def lock(self, *parts, rights="RD"):
        d = os.path.join(self.repo, *parts)
        if os.name == "nt":  # chmod does not lock on Windows. RD: only the data, so tearDown can undo it
            subprocess.run(["icacls", d, "/deny", f"{os.environ['USERNAME']}:({rights})"], check=True, capture_output=True)
        else:
            os.chmod(d, 0)
        self.locked.append(d)
        return d

    def link(self, target, *parts, folder=False):
        path = os.path.join(self.repo, *parts)
        try:
            os.symlink(target, path, target_is_directory=folder)
        except OSError as e:
            self.skipTest(f"no right to make symlinks here: {e}")  # Windows without Developer Mode
        return path

    def tearDown(self):
        for d in self.locked:
            if os.name == "nt":
                subprocess.run(["icacls", d, "/remove:d", os.environ["USERNAME"]], check=True, capture_output=True)
            else:
                os.chmod(d, 0o755)
        shutil.rmtree(self.tmp)

    def ev(self, tool="Grep", path=None, cwd=None):
        ti = {"pattern": "madeupdb"}
        if path is not None:
            ti["path"] = path
        return {"hook_event_name": "PostToolUse", "tool_name": tool, "tool_input": ti, "cwd": cwd or self.repo,
                "tool_response": {"mode": "files_with_matches", "numFiles": 0, "filenames": []}}


class SkipNote(Folder):
    # known hit
    def test_locked_folder_named_grep_with_path(self):
        d = self.lock("notes")
        p = run(self.ev(path=self.repo, cwd=self.tmp))
        self.assertEqual(p.returncode, 0)
        n = note(p)
        self.assertIsNotNone(n)
        self.assertIn(d, n)
        self.assertIn("permission denied", n)
        self.assertIn("did not cover", n)

    def test_locked_folder_named_glob_no_path_uses_cwd(self):
        d = self.lock("notes")
        n = note(run(self.ev(tool="Glob")))
        self.assertIsNotNone(n)
        self.assertIn(d, n)

    def test_relative_path_joined_to_cwd(self):
        os.makedirs(os.path.join(self.repo, "docs", "deep"))
        d = self.lock("docs", "deep")
        n = note(run(self.ev(path="docs")))
        self.assertIsNotNone(n)
        self.assertIn(d, n)

    def test_dot_path_named_without_dot(self):
        self.lock("notes")
        n = note(run(self.ev(path=".")))
        self.assertIn(os.path.join(self.repo, "notes"), n)
        self.assertNotIn("/./", n)

    # close clean
    def test_same_folder_unlocked_is_quiet(self):
        p = run(self.ev(path=self.repo))
        self.assertEqual((p.returncode, p.stdout, p.stderr), (0, "", ""))

    def test_true_zero_nothing_locked_is_quiet(self):
        shutil.rmtree(os.path.join(self.repo, "notes"))
        p = run(self.ev())
        self.assertEqual((p.returncode, p.stdout), (0, ""))

    def test_locked_folder_outside_searched_path_is_quiet(self):
        self.lock("notes")
        p = run(self.ev(path=os.path.join(self.repo, "docs")))
        self.assertEqual((p.returncode, p.stdout), (0, ""))

    # cap
    def test_cap_hit_says_so(self):
        for i in range(6):
            os.makedirs(os.path.join(self.repo, "docs", f"d{i}"))
        n = note(run(self.ev(), {"SKIP_NOTE_MAX_DIRS": "3"}))
        self.assertIsNotNone(n)
        self.assertIn("stopped early", n)
        self.assertIn("unknown", n)

    def test_many_locked_listed_up_to_five(self):
        for i in range(7):
            os.makedirs(os.path.join(self.repo, "docs", f"x{i}"))
            self.lock("docs", f"x{i}")
        n = note(run(self.ev()))
        self.assertIn("7 folders", n)
        self.assertIn("+2 more", n)
        self.assertEqual(n.count(os.path.join(self.repo, "docs", "x")), 5)

    # never in the way
    def test_other_tool_quiet(self):
        self.lock("notes")
        p = run(self.ev(tool="Read"))
        self.assertEqual((p.returncode, p.stdout), (0, ""))

    def test_file_path_quiet(self):
        p = run(self.ev(path=os.path.join(self.repo, "docs", "open.md")))
        self.assertEqual((p.returncode, p.stdout), (0, ""))

    def test_broken_input_quiet(self):
        p = run(None, raw="not json")
        self.assertEqual((p.returncode, p.stdout), (0, ""))


@unittest.skipIf(os.name != "nt" and os.geteuid() == 0, "chmod 000 does not lock a file for root")
class LockedFile(Folder):
    """A locked file in an open folder. rg reads files for Grep (exit 2) but only lists them for Glob
    (exit 0, the file is in the result), so the same file is a known hit for Grep and a close clean for Glob."""

    def grep(self, **tool_input):
        ev = self.ev(path=self.repo)
        ev["tool_input"].update(tool_input)
        return note(run(ev))

    def git(self, ignore):
        subprocess.run(["git", "init", "-q", self.repo], check=True)
        Path(self.repo, ".gitignore").write_text(ignore)

    # known hit
    def test_grep_names_the_file(self):
        f = self.lock("docs", "open.md")
        n = self.grep()
        self.assertIn(f"could not read the file {f} (permission denied)", n)
        self.assertNotIn("did not cover", n)  # that wording is for folders

    def test_grep_path_is_the_locked_file(self):
        f = self.lock("docs", "open.md")
        self.assertIn(f, note(run(self.ev(path=f))))

    def test_locked_folder_and_file_both_named(self):
        d, f = self.lock("notes"), self.lock("docs", "open.md")
        n = self.grep()
        self.assertIn(f"did not cover {d} (permission denied)", n)
        self.assertIn(f"could not read the file {f}", n)

    def test_many_locked_files_listed_up_to_five(self):
        for i in range(7):
            Path(self.repo, "docs", f"x{i}").write_text("made-up\n")
            self.lock("docs", f"x{i}")
        n = self.grep()
        self.assertIn("7 files", n)
        self.assertIn("+2 more", n)
        self.assertEqual(n.count(os.path.join(self.repo, "docs", "x")), 5)

    def test_glob_that_takes_the_file_or_is_not_read_names_it(self):
        f = self.lock("docs", "open.md")
        for glob in ("*.md", "**/*.md", "*.{txt,md}", "docs/**", "!*.py", "*.py *.md"):
            with self.subTest(glob=glob):
                self.assertIn(f, self.grep(glob=glob) or "")

    def test_ignored_folder_searched_by_name_names_it(self):
        self.git("docs/\n")
        f = self.lock("docs", "open.md")
        self.assertIsNone(self.grep())
        self.assertIn(f, self.grep(path=os.path.join(self.repo, "docs")))

    def test_include_glob_reads_an_ignored_file(self):
        self.git("*.md\n")
        f = self.lock("docs", "open.md")
        self.assertIsNone(self.grep())
        for glob in ("*.md", "**/*.md", "docs/**", "!*.py,*.md"):
            with self.subTest(glob=glob):
                self.assertIn(f, self.grep(glob=glob) or "")

    def test_ignore_file_takes_back_what_git_ignores(self):
        self.git("*.md\n")
        f = self.lock("docs", "open.md")
        for name in (".ignore", ".rgignore"):
            with self.subTest(name=name):
                Path(self.repo, name).write_text("!*.md\n")
                self.assertIn(f, self.grep() or "")
                self.assertIn(f, self.grep(path=os.path.join(self.repo, "docs")) or "")  # read from a parent
                os.remove(os.path.join(self.repo, name))

    @unittest.skipUnless(hasattr(os, "mkfifo"), "no named pipes here")
    def test_pipe_named_dot_ignore_does_not_hang(self):
        self.git("build/\n")
        os.mkdir(os.path.join(self.repo, "build"))
        os.mkfifo(os.path.join(self.repo, "build", ".ignore"))
        self.assertIn(self.lock("docs", "open.md"), self.grep() or "")

    def takes_back(self, text, seconds):
        spec = importlib.util.spec_from_file_location("skip", HOOK)
        skip = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(skip)
        Path(self.repo, ".ignore").write_bytes(text)
        return skip.takes_back(self.repo, [(self.repo, [".ignore"])], skip.time.monotonic() + seconds)

    def test_take_back_line_across_two_reads_is_seen(self):
        self.assertTrue(self.takes_back(b"a" * 65535 + b"\n!x\n", 60))
        self.assertFalse(self.takes_back(b"a\n" * 100000, 60))

    def test_ignore_file_not_read_in_time_keeps_the_files(self):
        self.assertTrue(self.takes_back(b"a\n", -1))

    def test_grep_path_is_a_link_to_the_locked_file(self):  # rg follows a link it is pointed at
        f = self.link(self.lock("docs", "open.md"), "link.md")
        self.assertIn(f"could not read the file {f}", note(run(self.ev(path=f))) or "")

    def test_time_cap_is_said_once_for_folders_and_files(self):
        n = note(run(self.ev(), {"SKIP_NOTE_MAX_SECONDS": "-1"}))
        self.assertEqual(n.count("stopped early"), 1)
        self.assertIn("other folders or files is unknown", n)

    def test_folder_cap_with_time_left_still_checks_files(self):
        Path(self.repo, "top.md").write_text("made-up\n")
        f = self.lock("top.md")
        n = note(run(self.ev(), {"SKIP_NOTE_MAX_DIRS": "1"}))
        self.assertIn(f, n)
        self.assertEqual(n.count("stopped early"), 1)

    # close clean
    def test_glob_tool_is_quiet(self):
        self.lock("docs", "open.md")
        self.assertIsNone(note(run(self.ev(tool="Glob"))))

    def test_same_file_unlocked_is_quiet(self):
        self.assertIsNone(self.grep())

    def test_glob_that_leaves_the_file_out_is_quiet(self):
        self.lock("docs", "open.md")
        for glob in ("*.py", "**/*.py", "*.{ts,tsx}"):
            with self.subTest(glob=glob):
                self.assertIsNone(self.grep(glob=glob))

    def test_git_ignored_file_is_quiet_others_named(self):
        self.git("*.log\n")
        Path(self.repo, "docs", "a.log").write_text("made-up\n")
        ignored, f = self.lock("docs", "a.log"), self.lock("docs", "open.md")
        n = self.grep()
        self.assertIn(f, n)
        self.assertNotIn(ignored, n)

    def test_ignore_rule_in_other_case_still_names_the_file(self):
        # core.ignorecase=true (the default on macOS and Windows) makes git match "*.MD" to open.md and "Docs/" to
        # docs; rg always compares case, so it reads the file and is denied. Reported by the repo owner on macOS.
        f = self.lock("docs", "open.md")
        for ignore in ("*.MD\n", "Docs/\n"):
            with self.subTest(ignore=ignore):
                self.git(ignore)
                subprocess.run(["git", "-C", self.repo, "config", "core.ignorecase", "true"], check=True)
                self.assertIn(f, self.grep() or "")

    def test_glob_does_not_open_an_ignored_folder(self):
        self.git("build/\n")
        os.mkdir(os.path.join(self.repo, "build"))
        Path(self.repo, "build", "a.md").write_text("made-up\n")
        self.lock("build", "a.md")
        self.assertIsNone(self.grep())
        self.assertIsNone(self.grep(glob="*.md"))

    def test_type_and_exclude_glob_do_not_beat_ignore_rules(self):
        self.git("*.md\n")
        self.lock("docs", "open.md")
        self.assertIsNone(self.grep(type="md"))
        for glob in ("!*.py", "!*.{py,txt}", "!*.{py,txt},!*.log"):
            self.assertIsNone(self.grep(glob=glob), glob)

    def test_ignore_file_without_a_take_back_changes_nothing(self):
        self.git("*.md\n")
        Path(self.repo, ".ignore").write_text("*.tmp\n")
        self.lock("docs", "open.md")
        self.assertIsNone(self.grep())

    def test_file_named_like_a_vcs_folder_is_quiet(self):
        Path(self.repo, "docs", ".git").write_text("gitdir: made-up\n")
        self.lock("docs", ".git")
        self.assertIsNone(self.grep())

    def test_file_in_git_folder_is_quiet(self):
        self.git("")
        self.lock(".git", "config")
        self.assertIsNone(self.grep())

    def test_symlink_to_locked_file_is_quiet(self):
        outside = Path(self.tmp, "outside.md")
        outside.write_text("made-up\n")
        self.link(self.lock(str(outside)), "docs", "link.md")
        self.assertIsNone(self.grep())


@unittest.skipUnless(os.name == "nt", "Windows only: files locked by an ACL, and links os.walk lists as files")
class WindowsLockedFile(Folder):
    # known hit
    def test_acl_locked_file_named_for_grep_not_glob(self):
        f = self.lock("docs", "open.md")
        self.assertTrue(os.access(f, os.R_OK))  # why the hook opens the file: os.access does not see the ACL
        self.assertIn(f"could not read the file {f}", note(run(self.ev())) or "")
        self.assertIsNone(note(run(self.ev(tool="Glob"))))

    # close clean: rg does not search a link it meets on the way, so nothing is missing
    def test_file_link_to_locked_file_is_quiet(self):
        Path(self.tmp, "outside.md").write_text("made-up\n")
        self.link(self.lock(self.tmp, "outside.md"), "docs", "link.md")
        self.assertIsNone(note(run(self.ev())))

    def test_folder_link_to_locked_folder_is_quiet(self):
        os.mkdir(os.path.join(self.tmp, "outside"))
        self.link(self.lock(self.tmp, "outside", rights="RD,S"), "docs", "link", folder=True)
        self.assertIn("link", next(os.walk(os.path.join(self.repo, "docs")))[2])  # S: os.walk calls it a file
        self.assertIsNone(note(run(self.ev())))

    def test_broken_folder_link_is_quiet(self):
        broken = self.link(os.path.join(self.tmp, "gone"), "docs", "broken", folder=True)
        self.assertIsNone(note(run(self.ev())))
        self.assertIsNone(note(run(self.ev(path=broken))))


if __name__ == "__main__":
    unittest.main()
