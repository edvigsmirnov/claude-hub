---
name: hey-review-my-work
description: Review non-code work and report only proven findings.
when_to_use: Use for /hey-review-my-work, "review my document", "review this design", "review the level data", "review the economy tables", "review this research", "review the work", "fix the findings". Reviews documents, data, designs and research in any field in the current session and reports only findings proven by a run, a calculation or a quote against a sourced criterion. Triages first and waits for approval; passes code inside the work to hey-review-my-code.
argument-hint: "[target and task | continue | finish | help]"
---

# Verified review of non-code work

Review the work yourself, in this session. The report holds only proven findings; a criterion that only judgement
can apply goes to the "needs your judgement" list.

`work.py` keeps all state in a work folder (inside `.git/`, or in `~/.cache/hey-review-my-work/` outside git), so a
review survives compaction and a new session. Run it from the reviewed folder:

```bash
python3 "${CLAUDE_SKILL_DIR}/work.py" <command>
```

## Help

`help`: read `HELP.md` and output its content exactly as written, as your whole reply.
