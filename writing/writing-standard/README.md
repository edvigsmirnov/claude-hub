---
name: writing-standard
description: Criteria for every text Claude writes for people or models, and an output style that applies them to replies.
author: Edvig Smirnov
---

# writing-standard

## What it does

The rule `writing-standards` lists the criteria every text Claude writes meets: replies, reports, documents, code
comments, commit messages, merge request descriptions, tickets, text shown to users and instructions for models.
Each text is written for a named reader: result first, words the reader knows, natural full sentences, as long as
the reader needs. Claude Code loads the rule at the start of every session, about 1100 tokens of context.

The output style `Writing standard` applies the rule to chat replies in place of a built-in style such as Concise.
It repeats the criteria on length, known terms, neutral labels, lists and closing lines, so that Claude gets them in
the system prompt of every request as well as in the rule.
It keeps Claude Code's coding instructions, keeps error reports, failing test output, security warnings and
confirmations of destructive actions whole, and answers in full when asked for detail.

Other items use the rule when it is installed: `code-review/hey-review-my-work` checks every text in its review
scope against it, and `task-management/hey-lets-work` asks at task setup who reads the task's texts.

## How to use

The rule needs nothing: it applies in every session once installed. To pick the style, run
`/output-style Writing standard`, or set `"outputStyle": "Writing standard"` in `~/.claude/settings.json` for
every project.
