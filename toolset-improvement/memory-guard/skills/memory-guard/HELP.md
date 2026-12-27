memory-guard: Show free memory and what each session runs.

## Commands

```
/memory-guard           free memory, and the programs of each session
/memory-guard help      this page
heavy --list            what /memory-guard shows
heavy 3 npm test        run a command, end it when it uses more than 3 GB
```

## Words

heavy       a command that Claude uses in its Bash tool
session     one running Claude Code
left open   the program still runs, but the command that started it ended
limit       the memory at which `heavy` ends a command (exit code 137)

## Examples

/memory-guard what can be closed?
/memory-guard why was my build killed?
