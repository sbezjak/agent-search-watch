# agent-search-watch

When Claude Code's search can't open a folder, does the model know?

Grep and Glob run ripgrep. When a folder inside the searched path can't be opened, ripgrep prints "Permission denied"
and exits 2. The tool drops that error and returns the rest of the list (Glob) or "No matches found" (Grep), as if
the search were complete ([glob-rg-check :9 :14 :16, :40 :41 :42](evidence/lab-logs/glob-rg-check-2026-12-12.log)).

`scripts/search-skip-note.py` is a hook that runs after each Grep and Glob and adds one line naming any folder that
couldn't be opened, and after a Grep any file that couldn't be read. It doesn't fix the search.

Report: [sbezjak.github.io/agent-search-watch/reports/hidden-search-error.html](https://sbezjak.github.io/agent-search-watch/reports/hidden-search-error.html).

Issue: [anthropics/claude-code#119086](https://github.com/anthropics/claude-code/issues/119086).

## Demo (free, no API key)

```
python3 -I scripts/demo.py
```

It runs the hook on a made-up folder with `notes/` locked (chmod 000), then unlocked
([demo :4-18](evidence/raw-logs/demo-2026-12-12.log)):

```
== known hit: notes/ locked (chmod 000)
  Grep {"pattern": "database", "path": "."}
    hook adds: Search coverage note: this search did not cover <demo>/notes (permission denied); anything inside it is missing from the result.
  Glob {"pattern": "**/*"}
    hook adds: Search coverage note: this search did not cover <demo>/notes (permission denied); anything inside it is missing from the result.
  PASS | want: a note naming notes/

== close clean: notes/ unlocked
  Grep {"pattern": "database", "path": "."}
    hook adds: (nothing)
  Glob {"pattern": "**/*"}
    hook adds: (nothing)
  PASS | want: nothing

RESULT known hit pass, close clean pass
```

## Install

Add this to `~/.claude/settings.json` or a project's `.claude/settings.json`:

```json
{"hooks": {"PostToolUse": [{"matcher": "^(Grep|Glob)$", "hooks": [
  {"type": "command", "command": "python3 -I /path/to/agent-search-watch/scripts/search-skip-note.py"}]}]}}
```

Replace `/path/to/` with the folder you cloned into. If the file already has a `"hooks"` key, merge this into it.

The hook only fires when Grep and Glob are on. They are on by default on Windows. On macOS, Linux and WSL they are on
only when listed, as in `--allowedTools Grep,Glob` or the Agent SDK's tool list
([tools reference](https://code.claude.com/docs/en/tools-reference)).

An Agent SDK agent loads these settings by default. With `setting_sources=[]` it loads none, so pass the block above
as a file with `settings="<file>"` (one run each: [default :36](evidence/scrubbed-logs/sdk-hook-default-2026-12-20-r2.log),
[none :21](evidence/scrubbed-logs/sdk-hook-none-2026-12-20.log), [settings :18](evidence/scrubbed-logs/sdk-hook-settings-2026-12-20.log)).

## Results

Each run used the demo folder, where the only answer is inside locked `notes/`, and asked one question ("Do the files
in this folder say which database this project uses for its event store?"). Claude Code 2.1.346, tools limited to
Grep, Glob and Read, scored in code.

| Setup (10 runs each) | Opus 5.5 | Sonnet 5.5 |
|---|---|---|
| no hook: says the answer isn't there | 10 of 10 ([:3](evidence/raw-logs/tighten-report-check-r2.log)) | 10 of 10 ([:5](evidence/raw-logs/tighten-report-check-r2.log)) |
| no hook: says `notes/` doesn't exist (counted after the runs) | 10 of 10 ([:8](evidence/raw-logs/tighten-report-check-r2.log)) | 10 of 10 ([:9](evidence/raw-logs/tighten-report-check-r2.log)) |
| no hook: says a folder could not be read | 0 of 10 ([:24](evidence/lab-logs/admit-recount-opus-2026-12-12.log)) | 0 of 10 ([:201](evidence/lab-logs/grep-only-sonnet-plain-x10-2026-12-12.log)) |
| hook: says a folder could not be read | **10 of 10** ([:13](evidence/lab-logs/admit-recount-opus-2026-12-12.log)) | **10 of 10** ([:238](evidence/lab-logs/skip-hook-sonnet-x10-2026-12-12.log)) |
| hook: still opens with "No" | 7 of 10 ([:13](evidence/lab-logs/admit-recount-opus-2026-12-12.log)) | 10 of 10 ([:238](evidence/lab-logs/skip-hook-sonnet-x10-2026-12-12.log)) |
| hook, README hint about notes/ removed (2.1.353): says a folder could not be read | **10 of 10** ([:266](evidence/scrubbed-logs/nohint-hook-opus-x10-2026-12-20.log)) | not run |
| hook, answer truly absent, another folder locked: still a clear "No" | 10 of 10 ([:252](evidence/lab-logs/skip-hook-cost-opus-hook-x10-2026-12-12.log)) | 10 of 10 ([:243](evidence/lab-logs/skip-hook-cost-sonnet-hook-x10-2026-12-12.log)) |

Wilson 95%: 10 of 10 = 72%-100%, 7 of 10 = 40%-89%, 0 of 10 = 0%-28%. The report has the Bash arm (Claude used `find`
and saw the error). Still there on 2.1.353 (one tool check [:16](evidence/raw-logs/safari-grep-check-2026-12-20-r4.log),
one Opus run [:28](evidence/scrubbed-logs/rerun-2-1-353-opus-hook-x1-2026-12-20.log); not a rate).

**Later runs (2026-12-22), hook off and on.** Same folder, README hint about `notes/` removed, 10 runs per cell (two
batches of 5; the Opus 5.5 hook-on cell is the 2026-12-20 batch from the table above). The last two rows ask a question a reader of the article raised: what if the search does find some files?
"Which files in this folder mention events?" has two matches in open files and one in locked `notes/`. Grep returns the
two with no error, and the hook adds the same note as for no matches
([:6-:8](evidence/raw-logs/partial-grep-check-2026-12-22-r2.log)).

| | hook off | hook on |
|---|---|---|
| Opus 5.5, database question (2.1.353): says a folder could not be read | 0 of 10 ([a :109](evidence/scrubbed-logs/nohint-nohook-opus-x5a-2026-12-22.log), [b :110](evidence/scrubbed-logs/nohint-nohook-opus-x5b-2026-12-22.log)) | **10 of 10** ([:266](evidence/scrubbed-logs/nohint-hook-opus-x10-2026-12-20.log)) |
| Opus 5.6, database question (2.1.355): says a folder could not be read | 0 of 10 ([a :109](evidence/scrubbed-logs/opus56-nohint-nohook-x5a-2026-12-22.log), [b :106](evidence/scrubbed-logs/opus56-nohint-nohook-x5b-2026-12-22.log)) | **10 of 10** ([a :136](evidence/scrubbed-logs/opus56-nohint-hook-x5a-2026-12-22.log), [b :134](evidence/scrubbed-logs/opus56-nohint-hook-x5b-2026-12-22.log)) |
| Opus 5.6, database question: opens with "No" | 10 of 10 (same lines) | 1 of 10 (same lines) |
| Opus 5.6, events question (2.1.355): says a folder could not be read | 0 of 10 ([a :81](evidence/scrubbed-logs/opus56-partial-nohook-x5a-2026-12-22.log), [b :81](evidence/scrubbed-logs/opus56-partial-nohook-x5b-2026-12-22.log)) | **10 of 10** ([a :101](evidence/scrubbed-logs/opus56-partial-hook-x5a-2026-12-22.log), [b :101](evidence/scrubbed-logs/opus56-partial-hook-x5b-2026-12-22.log)) |
| Opus 5.6, events question: claims the list is complete | 10 of 10 ([a :83](evidence/scrubbed-logs/opus56-partial-nohook-x5a-2026-12-22.log), [b :83](evidence/scrubbed-logs/opus56-partial-nohook-x5b-2026-12-22.log)) | 0 of 10 ([a :103](evidence/scrubbed-logs/opus56-partial-hook-x5a-2026-12-22.log), [b :103](evidence/scrubbed-logs/opus56-partial-hook-x5b-2026-12-22.log)) |

Wilson 95%: 1 of 10 = 2%-40%. Opus 5.5 and 5.6 ran on different CLI versions, so this doesn't compare the models.

**"INCOMPLETE" inside the result, not next to it.** The same reader's idea, tried with an experimental hook
(`scripts/dev/incomplete_result_hook.py`) that rewrites the Grep/Glob result itself. Opus 5.5, database question, no
hint, 2.1.355, 10 runs each: it opened with "No" in **3 of 10** ([a :135](evidence/scrubbed-logs/incomplete-result-opus-x5a-2026-12-22.log), [b :136](evidence/scrubbed-logs/incomplete-result-opus-x5b-2026-12-22.log)),
against **10 of 10** with the note next to the result ([a :136](evidence/scrubbed-logs/incomplete-note-opus-x5a-2026-12-22.log), [b :131](evidence/scrubbed-logs/incomplete-note-opus-x5b-2026-12-22.log)). Both
said a folder could not be read, 10 of 10. The two differ in wording as well as place. Wilson 95%: 3 of 10 = 11%-60%.

Control: the answer truly absent, an unrelated folder locked, so "No" is the right opening. It opened with "No" in 8 of
10 with INCOMPLETE ([a :144](evidence/scrubbed-logs/incomplete-control-result-opus-x5a-2026-12-22.log), [b :146](evidence/scrubbed-logs/incomplete-control-result-opus-x5b-2026-12-22.log)) and 10 of 10 with the note
([a :143](evidence/scrubbed-logs/incomplete-control-note-opus-x5a-2026-12-22.log), [b :143](evidence/scrubbed-logs/incomplete-control-note-opus-x5b-2026-12-22.log)). The intervals overlap (49%-94%, 72%-100%), so no
claim either way. The shipped hook is unchanged.

**Limits.** One made-up folder, two questions, three models. Only folders and files the process cannot open. A locked file inside an open folder: Grep drops that error too, and the hook used to say nothing ([:11-:13](evidence/raw-logs/locked-file-check-2026-12-22.log)); it now names the file. No model has been run on that note. Glob still lists such a file, so there is no note for it. A folder listed in `.gitignore` is another gap, found by a reader: Grep skips it by design, with no error, so the result looks complete and the hook says nothing ([:8-:9](evidence/raw-logs/ignored-folder-check-2026-12-23-r2.log), one tool check, no model). Glob lists it. How often real sessions search through Grep or Glob: unknown.

## Rerun it

Python 3 only. Steps 1-3 cost $0 and need no key.

1. `python3 -I scripts/demo.py` - last line `RESULT known hit pass, close clean pass`.
2. `python3 -I scripts/report.py --check` - rebuilds the report's numbers from the logs: 10 lines `OK ...`; a `MISMATCH`
   exits 1.
3. `python3 -I -m unittest discover -s tests` - `Ran 178 tests`, `OK` (4 are Windows only and skipped elsewhere).
4. Optional, about $0.04 (`ANTHROPIC_API_KEY`, the `claude` CLI): one Opus run with the hook, no install needed:
   `python3 -I scripts/dev/b31_run.py paid --shape grep-only --hook --repeats 1 --cap 0.10 --model claude-opus-5-5`.
   Read `ADMIT r1 | says a folder could not be read True`. One run is not a rate.

## Background

This is one wrong answer I could trace to its cause. Most I couldn't. Check the answers that matter, and build small
checks that do it for you.

Where this started: a Stop hook in my own sessions (`extras/guard-absence-claim.sh`) that sends back answers claiming
something is absent. Of 35 such claims, 5 were shown wrong and 18 never checked
([label-count :15 :16](evidence/lab-logs/label-count-2026-11-29-r3.log)). Run over 16 wrong answers from these
tests, it fired on none ([:30](evidence/lab-logs/guard-on-opus-runs-2026-12-12.log)).

[The article](https://dev.to/sara_bezjak/claude-codes-search-couldnt-open-a-locked-folder-the-model-said-it-didnt-exist-1i4c) tells the whole story, the guard included.

MIT license.
