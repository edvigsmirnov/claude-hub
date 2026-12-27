memory-guard: Queue heavy commands and limit their memory.

## Commands

```
/memory-guard           show the limits and the running jobs
/memory-guard on        choose the limits and turn them on
/memory-guard off       remove the limits
/memory-guard help      this page
heavy 3 npm test        start a job that needs 3 GB when there is room
heavy --list            the running jobs of all sessions
```

## Words

job       a test run, build or other command started with `heavy`
reserve   the memory a job counts for while it runs, used or not
limit     the memory at which a job is ended; the reserved GB, or --limit GB

## Examples

heavy --limit 8 6 npm run build       reserve 6 GB, end it at 8 GB
heavy --wait 1800 5 ./gradlew build   wait up to 30 minutes for room

## Settings

~/.config/memory-guard/settings.json, written by /memory-guard on
