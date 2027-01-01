---
name: memory-guard
description: Shows every session how much memory is free and what the others run, so that several sessions do not freeze the computer.
author: Edvig Smirnov
requires: python3 3.10 or later; on Windows also Git for Windows
---

# memory-guard

## What it does

Several Claude Code sessions that run tests, builds or a Unity Editor at the same time can use up the memory of the
computer. This item lets each session see what is free and decide for itself. Nothing waits and nothing is refused.

- At its start, every session is told to look at the free memory before a heavy command. With enough memory it starts
  the command beside the programs of other sessions, without waiting for them. When memory is short, it uses fewer
  workers, sets a limit or asks another session. Sessions take turns only for release builds, full asset imports and
  performance measurements.
- `heavy --list` shows the free memory and which programs each session runs:

  ```
  7.2 of 14.7 GB of memory available, 25.4 of 31.3 GB of swap free
  this session: node 1.2 GB (4 processes)
  session "map-editor": Unity 5.5 GB (left open)
  ```

- `heavy 3 npm test` runs a command and ends it when it uses more than 3 GB and the memory of the computer runs out.
  Until then, the command goes on over its limit. Claude chooses when to set such a limit. Memory runs out when one of
  these is true:
  - At most a tenth of the memory and a tenth of the swap are left. At this point
    [earlyoom](https://github.com/rfjakob/earlyoom), which some Linux systems run, ends programs.
  - On Linux, all programs of the user have waited for memory more than half of the time for 10 seconds. Ubuntu ends
    programs when this lasts 20 seconds.
- When less than a quarter of the memory is available, or less than the limit given to `heavy`, Claude gets these
  figures together with the result of a heavy command.
- When Claude ends a turn while less than a quarter of the memory is available, and its session has left a program of
  0.25 GB or more open, it is asked to close the program or to say what it is still needed for, at most every 30
  minutes. Runs of `claude -p` are not asked.

A session never closes a program of another one: it sends that session a message.

## How to use

| Command | What it does |
|---|---|
| `/memory-guard` | Show free memory and what each session runs. |
| `/memory-guard help` | Show the help page. |

`heavy` is a command of Claude's Bash tool. It is not on the `PATH` of your own terminal.

### Differences between systems

| | Linux | macOS | Windows |
|---|---|---|---|
| Free memory, programs of running commands, limits | yes | yes | yes |
| Time that programs wait for memory ends a command over its limit | yes | no | no |
| Programs left open are matched to their session | yes | yes, except programs of macOS itself | no: they are missing in the list, and Claude is not asked about them, except an Android emulator whose command still runs |
| Swap | exact | the current size, which macOS enlarges when needed | an estimate |

A limit is checked every second, so a command that grows fast can pass it for a moment. A program that a command hands
to the system to start, as `open` does on macOS, belongs to no session.

## Install notes

1. Check in a terminal, on Windows in Git Bash, that `python3 --version` prints 3.10 or later. On Windows,
   the [Python install manager](https://docs.python.org/3/using/windows.html) provides `python3`; an installation
   that has only `python` or `py` is not enough, since the hooks start `python3`.
2. Start Claude Code in the clone of this hub and ask: "install `toolset-improvement/memory-guard`".
3. Restart Claude Code and run `/memory-guard`. Its answer names the free memory.

When `/memory-guard on` was used with version 1.0.0 of `memory-guard-plugin`, run `/memory-guard off` before the
update: it removes the limits that version set, and later versions cannot.

### When something does not work

| What you see | Cause and fix |
|---|---|
| `heavy: command not found` | In Claude's Bash tool: the plugin is not loaded. Restart Claude Code and look for `memory-guard-plugin@skills-dir` in `/plugin`. In your own terminal: use `/memory-guard`. |
| An error of the `python3` hook at every command | `python3` is missing or older than 3.10. Install it as in step 1. |
| `heavy: ENDED at 5.2 GB, over its limit of 5 GB, because memory was nearly used up` or `because programs waited for memory`, exit code 137 | The command used more than its limit, and the memory of the computer ran out. Ask Claude to use fewer workers, or close other programs and run it again. |
| `Killed`, or exit code 137 without a line of `heavy` | The system ended the command, most often because the memory ran out. Run `/memory-guard` to see what holds it. |
