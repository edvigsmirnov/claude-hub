memory-guard: Show free memory and what each session runs.

## Commands

```
/memory-guard           free memory, and the programs of each session
/memory-guard help      this page
heavy --list            what /memory-guard shows
heavy 3 npm test        run a command, end it over 3 GB if memory runs out
```

## Words

heavy       a command that Claude uses in its Bash tool
session     one running Claude Code
left open   the program still runs, but the command that started it ended
limit       over it, `heavy` ends a command if memory runs out (code 137)
runs out    the system would soon end programs itself

## Examples

/memory-guard what can be closed?
/memory-guard why was my build killed?
