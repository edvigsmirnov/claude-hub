#!/usr/bin/env python3
import json
import os
import sys
import tempfile

TAIL_BYTES = 400_000


def read_token_setting(name, default):
    value = os.environ.get(name, str(default)).strip()
    if not value.isdigit() or int(value) == 0:
        sys.exit(f"context-guard: {name} must be a positive whole number of tokens, not {value!r}")
    return int(value)


def read_context_tokens(transcript_path):
    with open(transcript_path, "rb") as transcript:
        transcript.seek(0, os.SEEK_END)
        size = transcript.tell()
        transcript.seek(max(0, size - TAIL_BYTES))
        lines = transcript.read().decode("utf-8", errors="ignore").splitlines()
    for line in reversed(lines):
        try:
            entry = json.loads(line)
        except ValueError:
            continue
        if entry.get("type") != "assistant" or entry.get("isSidechain"):
            continue
        usage = (entry.get("message") or {}).get("usage")
        if usage:
            return (usage.get("input_tokens", 0)
                    + usage.get("cache_read_input_tokens", 0)
                    + usage.get("cache_creation_input_tokens", 0))
    return 0


def main():
    first_warning = read_token_setting("CONTEXT_GUARD_FIRST_WARNING", 350_000)
    warning_step = read_token_setting("CONTEXT_GUARD_WARNING_STEP", 50_000)
    hook_input = json.load(sys.stdin)
    transcript_path = hook_input.get("transcript_path")
    if not transcript_path or not os.path.exists(transcript_path):
        return
    tokens = read_context_tokens(transcript_path)
    state_path = os.path.join(tempfile.gettempdir(), f"context-guard-{hook_input.get('session_id', 'none')}")
    if tokens < first_warning:
        if os.path.exists(state_path):
            os.remove(state_path)
        return
    band = (tokens - first_warning) // warning_step
    try:
        with open(state_path) as state:
            warned_band = int(state.read().strip())
    except (OSError, ValueError):
        warned_band = -1
    if band <= warned_band:
        return
    with open(state_path, "w") as state:
        state.write(str(band))
    if band == 0:
        request = ("Finish the change you are making in all files it belongs to and run its check; start nothing "
                   "after it. Then save the work state and stop.")
    else:
        request = "Save the work state now: finish only the current edit, then save and stop."
    note = (f"Context guard: context is about {tokens // 1000}k tokens. {request} If a check, script, server "
            "or other run you started is still going: when the next session of this work starts by itself, ask "
            "nothing, since nobody may be there to answer; let a run finish whose result the work needs and "
            "save after it, keep open what the user asked to keep or the next step uses, and stop the rest. "
            "Otherwise first ask the user through AskUserQuestion, once per run, whether it finishes in this "
            "session or stops now; until the answer, do not stop it, save or clear the context, and when it is "
            "to finish, save after its result.")
    print(json.dumps({"hookSpecificOutput": {"hookEventName": "PostToolUse", "additionalContext": note}}))


if __name__ == "__main__":
    main()
