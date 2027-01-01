---
name: memory-guard
description: Show free memory and what each session runs.
when_to_use: Use for /memory-guard, "how much memory is free", "what uses the memory", "which sessions run something heavy", "which programs were left open", "why was my command killed", "my computer freezes when Claude runs tests". Reads the memory of the computer and the programs of every Claude Code session with the `heavy` command.
argument-hint: "[help]"
---

# Shared memory

`heavy --list` prints the free memory and swap, then the programs of each session from 0.25 GB on. `heavy GB COMMAND`
runs a command and ends it when it uses more than GB and the memory of the computer runs out; until then it goes on over
its limit. The plugin `memory-guard-plugin` puts `heavy` on the `PATH` of the Bash tool; without the plugin, run
`python3 ${CLAUDE_SKILL_DIR}/heavy.py` in its place.

## Actions

- `help`: output `HELP.md` from this skill's folder verbatim, nothing else.
- Anything else, also no argument: run `heavy --list` and answer from it: how much is free, which session holds the
  most and which programs only stay open. "left open" means that the command that started the program has ended.
  Programs outside Claude Code, such as the browser, are not in the list.

Close a program only when this session started it. For one of another session, send that session one message with
SendMessage; ask the user about one of a closed session.

## Why a command ended

- `heavy: ENDED at N GB, over its limit of M GB, because ...`, exit code 137: the command used more than the limit it was
  given, and the system was close to ending programs itself. The line goes on with the sign of it: `memory was nearly
  used up` (at most a tenth of memory and of swap left) or `programs waited for memory` (on Linux, more than half of the
  time for 10 seconds). Use fewer workers or a smaller part, or run it again when more memory is free. Processes that
  share memory can count it once each, so a job of many processes needs a higher limit than it really uses.
- "Killed" or exit code 137 without that line: the system ended the command, most often because the memory of the whole
  computer ran out. Look at `heavy --list` before trying again.
