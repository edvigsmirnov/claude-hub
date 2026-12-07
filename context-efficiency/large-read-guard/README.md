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

Counted as whole-file reads: `Read` without `limit`, and shell commands that start with `cat`, `nl`, `head`,
`tail` or `sed -n`, after an optional `cd <folder> &&`. The prefixes `rtk read` and `rtk proxy` of the `rtk`
output filter count too. Other large shell output (tests, diffs, a read chained after them) is not flagged.

## How to use

The hook runs on its own once the plugin is installed. The outline step works best with the `ast-grep-outline`
skill (see the third-party list in the hub README).
