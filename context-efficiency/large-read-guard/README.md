---
name: large-read-guard
description: Hook plugin that notes whole-file reads over 20k characters and points Claude to reading by outline and line range.
author: Edvig Smirnov
requires: python3
---

# large-read-guard

## What it does

A PostToolUse hook on `Read` and `Bash` adds a note to Claude's context after a whole-file read that returned
more than 20,000 characters: outline the file first, then read only the needed range. It never blocks.

Counted as whole-file reads: `Read` without `limit`, and shell commands that print a file (`cat`, `nl`, `head`,
`tail`, `sed -n`). Other large output, such as test runs or diffs, is not flagged.

## How to use

The hook runs on its own once the plugin is installed. The outline step works best with the `ast-grep-outline`
skill from https://github.com/ast-grep/agent-skill.
