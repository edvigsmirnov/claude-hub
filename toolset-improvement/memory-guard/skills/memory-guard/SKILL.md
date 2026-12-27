---
name: memory-guard
description: Queue heavy commands and limit their memory.
when_to_use: Use for /memory-guard, "turn on the memory limits", "turn off the memory limits", "change the memory limits", "why was my command killed", "which heavy jobs are running", "my computer freezes when Claude runs tests". Sets up the `heavy` command, which starts tests and builds only when enough memory is free.
argument-hint: "[on | off | status | help]"
---

# Memory limits

`heavy GB COMMAND` starts a command once enough memory is free, counts the jobs of all sessions and ends a job that
goes over its limit. On Linux with systemd, `on` also limits every ordinary command that Claude Code runs.

`python3 ${CLAUDE_SKILL_DIR}/setup_limits.py <action>` does all changes and prints what it wrote or removed; never
write or delete those files by hand. On Windows without `python3`, use `python` or `py -3`.

## Actions

The first word of the arguments picks the action; with none, run `status`.

- `on`:
  1. Run `propose`, and `status` to see limits that are already set. Show the limits in plain words: how much heavy
     jobs get together, what stays free for the desktop and, on Linux with systemd, the limit of one ordinary command
     and the swap.
  2. Ask through AskUserQuestion whether to use these limits or to change one. Skip the question when the request
     names the values. Raise the jobs value only when one job the user runs needs more than it: what jobs get is
     missing for the editor, the browser and the other sessions.
  3. Run `on` with an option for every limit you showed, also for those the user takes as proposed: an option that is
     left out keeps its earlier value. When it stops because of a file or setting it did not write, show the message
     and ask before moving anything away.
  4. Say what is left to do: a `note:` line of the output, and a restart of Claude Code, since the plugin and the
     limit of ordinary commands apply to sessions that start afterwards.
- `status`: run `status` and answer from it. A `problem:` line names its fix.
- `off`: run `off`. Name the file it kept and when to delete it.
- `help`: output `HELP.md` from this skill's folder verbatim, nothing else.

## Why a command ended

- Exit code 75 from `heavy`: there was no room, and nothing started. The message names the running jobs. Do other work
  and try again, or run the command in the background with `heavy --wait 1800 GB COMMAND`.
- Exit code 137 or "Killed", and on Linux also 143 when nobody stopped the command: it went over its limit. `status`
  lists the last ones. Use fewer workers or a smaller part, or reserve more; the same command again ends the same way.
- `heavy: ENDED at N GB` for a job whose processes need less together: on macOS, Windows and Linux without systemd,
  memory that the processes share counts once for each of them. Use fewer workers or raise the limit of the job with
  `heavy --limit GB GB COMMAND`.
- A command under `--no-limit` that ends at the limit of an ordinary command: on Linux with systemd only a command that
  starts a systemd group of its own leaves that limit. Reserve the memory without `--no-limit` instead.
- `GB is a whole number from 1 to N`: the job asks for more than all jobs may use together. Reserve less, or raise the
  jobs value with `on` when the computer has the memory for it.
