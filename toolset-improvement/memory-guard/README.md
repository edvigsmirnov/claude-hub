---
name: memory-guard
description: Queue and memory limits for tests, builds and other heavy commands, so that several sessions do not freeze the computer.
author: Edvig Smirnov
requires: python3 3.10 or later; on Windows also Git for Windows
---

# memory-guard

## What it does

Several Claude Code sessions that run tests, builds or a Unity Editor at the same time can use up the memory of the
computer. This item makes them take turns: Claude starts such commands with `heavy`, which waits until enough memory is
free and ends a job that goes over its limit. A hook refuses heavy commands started without it.

A Unity Editor, emulator or build daemon that stays open keeps its memory from the other sessions. When Claude ends a
turn and its session has left such a program open, a hook asks it to close the program or to say what it is still
needed for, at most every 30 minutes; runs of `claude -p` are not asked. A session that finds no room is told which
session holds the memory and can ask it, by a message between the sessions, to close the program. No session closes a program of another one. A program
that a command hands to the system to start, as `open` does on macOS, does not count.

| | macOS, Windows | Linux with systemd |
|---|---|---|
| Heavy jobs of all sessions wait for room | yes | yes |
| A heavy job over its limit | is ended by `heavy`, which measures it every second | is ended by Linux at once |
| A program left open after its command ended | counts in the queue, has no limit | counts in the queue, keeps its limit |
| Ordinary commands of Claude Code | have no limit | have a limit each and one together |
| Terminal windows | no change | are ended last when memory runs out |

Linux without systemd, as in most containers, works like macOS and Windows.

## How to use

| Command | What it does |
|---|---|
| `/memory-guard` | Queue heavy commands and limit their memory. |
| `/memory-guard on` | Choose the limits and turn them on. |
| `/memory-guard status` | Show the limits, the running jobs and the last commands ended over a limit. |
| `/memory-guard off` | Remove the limits. |
| `/memory-guard help` | Show the help page. |

## Install notes

Nothing is limited or refused before step 3.

1. Check in a terminal, on Windows in Git Bash, that `python3 --version` prints 3.10 or later. On Windows,
   the [Python install manager](https://docs.python.org/3/using/windows.html) provides `python3`; an installation
   that has only `python` or `py` is not enough, since the hooks start `python3`.
2. Start Claude Code in the clone of this hub and ask: "install `toolset-improvement/memory-guard`".
3. Run `/memory-guard on`. It proposes limits that fit the memory of your computer and writes them after your answer.
4. When its answer has a note that `heavy` is not on `PATH`, add the folder it names, `~/.local/bin`, to `PATH`.
   Claude Code uses the same folder, and
   [its guide](https://code.claude.com/docs/en/troubleshoot-install#verify-your-path) has the commands for each system.
5. Restart Claude Code. `heavy --list` in a terminal now prints `no heavy job is running`, and
   `heavy 1 python3 -c "print('ok')"` prints `ok`.

To change the limits, run `/memory-guard on` again. After an update of the item, `/memory-guard status` says when it has
to be run again.

To remove the item, run `/memory-guard off` first, then ask in the clone of the hub: "remove
`toolset-improvement/memory-guard`". Without `off`, the `heavy` command and, on Linux with systemd, the limits stay.

### When something does not work

| What you see | Cause and fix |
|---|---|
| `heavy: command not found` | `~/.local/bin` is not on `PATH`, or the terminal was open before you added it. |
| An error of the `python3` hook at every command | `python3` is missing or older than 3.10. Install it as in step 1. |
| `heavy: NOT STARTED after 90 s` | Other jobs or other programs hold the memory; the message names the jobs. Wait, or close something. |
| `heavy: ENDED at 5.2 GB, over its limit of 5 GB` | The job needed more than its limit. Give it fewer workers or a higher limit: `heavy --limit 8 5 npm test`. |
| `Killed`, or exit code 137 or 143 | On Linux with systemd: the command went over its limit, a job as well as an ordinary command. `/memory-guard status` lists the last ones. |
| `GB is a whole number from 1 to 9` | The job asks for more than all jobs may use together. Ask for less, or raise the limit with `/memory-guard on`. |
