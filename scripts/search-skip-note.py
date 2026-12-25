#!/usr/bin/env python3
"""A PostToolUse hook on Grep and Glob: say which folders the search could not open, and which files Grep could not read.

Why: Claude Code's Grep and Glob skip a folder they cannot open with no error, so the result looks the same as a true
0 (evidence/raw-logs/grep-silent-check-2026-12-12-r2.log :25 vs :9). Grep does the same with a file it cannot read
inside a folder it can (evidence/raw-logs/locked-file-check-2026-12-22.log :11-:13). After each search this hook walks
the searched path itself; when something could not be opened it adds one line next to the tool result, through
hookSpecificOutput.additionalContext. Quiet when nothing was skipped. No model call. It doesn't fix the search,
and it sees only permission errors, not any other reason a search may miss.

Files are checked for Grep only: Glob lists a file by name without opening it, so a locked file is still in its
result. Files Grep would not have opened are left out: version control folders, a simple glob like "*.py" or
"*.{ts,tsx}", and what git ignores. A filter this hook does not read (type, any other glob, .ignore files) leaves the
file in the note: naming one too many is safer than staying quiet.

Settings (matcher must be anchored, the docs test it as an unanchored regex):
  "PostToolUse": [{"matcher": "^(Grep|Glob)$", "hooks": [{"type": "command",
                   "command": "python3 -I /path/to/search-skip-note.py"}]}]

Env: SKIP_NOTE_MAX_DIRS (default 20000) and SKIP_NOTE_MAX_SECONDS (default 2) cap the walk on huge folders; when a
cap is hit the note says the check stopped early. Never blocks: always exit 0, prints nothing on bad input.
"""

import json
import os
import re
import stat
import subprocess
import sys
import time
from pathlib import Path

SHOW = 5
VCS = {".git", ".svn", ".hg", ".bzr", ".jj", ".sl"}  # Grep passes --glob !<each> to rg (glob-rg-check-2026-12-12.log :40)
SIMPLE_GLOB = re.compile(r"(?:\*\*/)?\*\.(?:([\w.]+)|\{([\w.,]+)\})")


def walk(root, max_dirs, max_seconds, listed=None):
    """Return (folders that could not be opened, stopped early?). Symlinks are not followed, like rg by default.
    With a list in `listed`, also put (folder, file names) there for unreadable(), without version control names."""
    denied = []

    def onerror(err):
        if isinstance(err, PermissionError):
            denied.append(err.filename)

    start = time.monotonic()
    seen = 0
    for folder, dirs, names in os.walk(root, onerror=onerror):
        if listed is not None:
            dirs[:] = [d for d in dirs if d not in VCS]
            listed.append((folder, [n for n in names if n not in VCS]))  # .git is a file in a worktree
        seen += 1
        if seen >= max_dirs or time.monotonic() - start > max_seconds:
            return denied, True
    return denied, False


def locked(path):
    """True for a regular file this process may not read. Symlinks, sockets and vanished files are not counted."""
    try:
        if not stat.S_ISREG(os.lstat(path).st_mode):  # first: on Windows os.walk lists some folder links as files
            return False
        if os.name == "nt":  # os.access says yes to a file an ACL denies, so open it
            os.close(os.open(path, os.O_RDONLY))
            return False
        return not os.access(path, os.R_OK)
    except PermissionError:
        return True
    except OSError:
        return False


def unreadable(listed, glob, deadline):
    """Return (files that could not be read, stopped early?), without files a simple glob leaves out."""
    m = SIMPLE_GLOB.fullmatch(glob or "")
    ends = tuple("." + e for e in (m.group(1) or m.group(2)).split(",") if e) if m else ("",)
    files = []
    for folder, names in listed:
        for name in names:
            if time.monotonic() > deadline:
                return files, True
            if name.endswith(ends) and locked(os.path.join(folder, name)):
                files.append(os.path.join(folder, name))
    return files, False


def takes_back(root, listed, stop):
    """True when a .ignore or .rgignore that rg reads has a "!" line: rg may then search what git ignores. Also True
    when the time runs out before that is known. Only regular files are read, and opening a pipe does not wait."""
    here = [folder for folder, names in listed if ".ignore" in names or ".rgignore" in names]
    flags = os.O_RDONLY | getattr(os, "O_NONBLOCK", 0) | getattr(os, "O_BINARY", 0)
    for folder in here + [str(p) for p in Path(root).parents]:
        for name in (".ignore", ".rgignore"):
            if time.monotonic() > stop:
                return True
            try:
                with open(os.open(os.path.join(folder, name), flags), "rb") as f:
                    if not stat.S_ISREG(os.fstat(f.fileno()).st_mode):
                        continue
                    last = b"\n"
                    while chunk := f.read(65536):
                        if b"\n!" in last + chunk or time.monotonic() > stop:
                            return True
                        last = chunk[-1:]
            except OSError:
                pass
    return False


def not_ignored(files, root, timeout, folders_only=False):
    """Leave out files git ignores, as Grep does. All of them stay when git cannot say, or when root itself is
    ignored: rg does search an ignored folder it is pointed at. With folders_only, only an ignored folder above a file
    leaves it out: an include glob makes rg read an ignored file, but not enter an ignored folder."""
    checks = []
    for f in files:
        parts = os.path.relpath(f, root).split(os.sep)
        ends = range(1, len(parts)) if folders_only else [len(parts)]
        checks.append(["./" + "/".join(parts[:i]) for i in ends])
    names = ["."] + sorted({n for check in checks for n in check})
    try:
        p = subprocess.run(["git", "-c", "core.fsmonitor=false", "-c", "core.ignorecase=false", "-C", root, "check-ignore", "--no-index", "--stdin", "-z"],
                           input=b"\0".join(map(os.fsencode, names)) + b"\0", capture_output=True, timeout=timeout)
    except (OSError, subprocess.SubprocessError):
        return files
    out = {os.fsdecode(x) for x in p.stdout.split(b"\0")}
    if p.returncode != 0 or "." in out:  # 1: none ignored, 128: not a repository
        return files
    return [f for f, check in zip(files, checks) if not out.intersection(check)]


def listing(paths):
    return ", ".join(paths[:SHOW]) + (f" +{len(paths) - SHOW} more" if len(paths) > SHOW else "")


def message(denied, stopped, files=(), files_stopped=False):
    parts = []
    if len(denied) == 1:
        parts.append(f"this search did not cover {denied[0]} (permission denied); "
                     "anything inside it is missing from the result.")
    elif denied:
        parts.append(f"this search did not cover {len(denied)} folders (permission denied): {listing(denied)}; "
                     "anything inside them is missing from the result.")
    if len(files) == 1:
        parts.append(f"this search could not read the file {files[0]} (permission denied); "
                     "any match in it is missing from the result.")
    elif files:
        parts.append(f"this search could not read {len(files)} files (permission denied): {listing(files)}; "
                     "any match in them is missing from the result.")
    if stopped and files_stopped:
        parts.append("The skip check stopped early (size or time cap), so whether the search skipped other folders or "
                     "files is unknown.")
    elif stopped:
        parts.append("The skip check stopped early (size cap), so whether the search skipped other folders is "
                     "unknown.")
    elif files_stopped:
        parts.append("The file check stopped early (time cap), so whether the search skipped other files is unknown.")
    return "Search coverage note: " + " ".join(parts)


def main():
    try:
        event = json.loads(sys.stdin.read())
        tool = event.get("tool_name")
        if tool not in ("Grep", "Glob"):
            return
        cwd = event.get("cwd") or os.getcwd()
        tool_input = event.get("tool_input") or {}
        path = tool_input.get("path") or cwd
        root = os.path.normpath(os.path.join(cwd, os.path.expanduser(path)))  # an absolute path wins over cwd
        max_dirs = int(os.environ.get("SKIP_NOTE_MAX_DIRS", "20000"))
        max_seconds = float(os.environ.get("SKIP_NOTE_MAX_SECONDS", "2"))
        denied, stopped, files, files_stopped = [], False, [], False
        if os.path.isdir(root):
            deadline = time.monotonic() + max_seconds
            listed = [] if tool == "Grep" else None
            denied, stopped = walk(root, max_dirs, max_seconds, listed)  # all folders first, then files in what is left
            if listed and time.monotonic() < deadline:
                files, files_stopped = unreadable(listed, tool_input.get("glob"), deadline)
            else:
                files_stopped = bool(listed)  # no time left: no file was checked
            glob = tool_input.get("glob") or ""
            globs = re.split(r"\s+|,(?![^{}]*\})", glob)  # as Grep does: spaces, and commas outside braces
            includes = any(g and g[0] != "!" for g in globs)  # an include glob beats ignore rules
            simple = bool(SIMPLE_GLOB.fullmatch(glob))
            stop = max(deadline, time.monotonic() + 0.1)
            if files and (simple or not includes) and not takes_back(root, listed, stop):  # else: unsure, so all stay
                files = not_ignored(files, root, max(0.2, deadline - time.monotonic()), folders_only=includes)
        elif tool == "Grep" and locked(os.path.realpath(root)):  # one file: no filter applies, and rg follows a link
            files = [root]
        if not (denied or stopped or files or files_stopped):
            return
        print(json.dumps({"hookSpecificOutput": {"hookEventName": "PostToolUse",
                                                 "additionalContext": message(denied, stopped, files, files_stopped)}}))
    except Exception:
        return


if __name__ == "__main__":
    main()
    sys.exit(0)
