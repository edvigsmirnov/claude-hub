#!/bin/bash
# ════════════════════════════════════════════════════════════════════════════
# Claude Code status line: reads the session JSON on stdin and prints one line.
#
# Dependencies: bash, jq, git
#
# Default: 🌿 main★ │ Opus 5.5 / high │ Context: 124k / 500k ▓▓░░░░ 25% │ 5h: ▓▓░░░░ 35% ↻ 2h 15m │ Week: ▓▓▓▓░░ 66% ↻ Sun 03:00 AM │ Session: 1h 4m
#
# Bars and percentages are green below 60%, yellow below 90%, red from 90%. The line fits the
# terminal width that Claude Code passes in COLUMNS. When it is too wide, the labels shorten to CTX
# and WK, the branch is shortened to 16 columns, then the duration, the bars and the weekly quota
# are dropped in that order, then the branch is shortened to 8 columns.
#
# Based on claude-code-statusline (https://github.com/ohugonnot/claude-code-statusline):
#
# MIT License
#
# Copyright (c) 2026 Odilon Hugonnot
#
# Permission is hereby granted, free of charge, to any person obtaining a copy of this software
# and associated documentation files (the "Software"), to deal in the Software without
# restriction, including without limitation the rights to use, copy, modify, merge, publish,
# distribute, sublicense, and/or sell copies of the Software, and to permit persons to whom the
# Software is furnished to do so, subject to the following conditions:
#
# The above copyright notice and this permission notice shall be included in all copies or
# substantial portions of the Software.
#
# THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR IMPLIED, INCLUDING
# BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY, FITNESS FOR A PARTICULAR PURPOSE AND
# NONINFRINGEMENT. IN NO EVENT SHALL THE AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM,
# DAMAGES OR OTHER LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
# OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE SOFTWARE.
# ════════════════════════════════════════════════════════════════════════════

# ── Configuration (environment variables, e.g. in the env key of settings.json) ──
STATUSLINE_TIMEZONE="${STATUSLINE_TIMEZONE:-}"         # e.g. "America/New_York", empty = system default
STATUSLINE_SHOW_WEEKLY="${STATUSLINE_SHOW_WEEKLY:-1}"  # set to 0 to hide the weekly quota
STATUSLINE_BARS="${STATUSLINE_BARS:-1}"                # set to 0 to show percentages without bars
STATUSLINE_RESERVE="${STATUSLINE_RESERVE:-0}"          # columns kept free, e.g. for notifications beside the line
# NO_COLOR (any value) turns colours off, as https://no-color.org describes.

# Width counting and the "…" below need a UTF-8 locale whatever the caller's locale is.
export LC_ALL=C.UTF-8
shopt -s extglob

# ── Helpers ───────────────────────────────────────────────────────────────────
tz_date() {
    local tz="$1"; shift
    if [ -n "$tz" ]; then TZ="$tz" date "$@"; else date "$@"; fi
}

format_remaining() {
    local secs="$1"
    [ "$secs" -le 0 ] 2>/dev/null && return
    local h=$(( secs / 3600 )) m=$(( (secs % 3600) / 60 ))
    if [ $h -gt 0 ]; then echo "${h}h ${m}m"
    elif [ $m -gt 0 ]; then echo "${m}m"
    else echo "<1m"
    fi
}

# Coerce to a bare non-negative integer. Drops the decimal part then strips any
# non-digit. Critical: percentages/resets flow into $(( )), where a value like
# "x[$(cmd)]" would execute cmd via arithmetic array-subscript evaluation.
num() {
    local v="${1%%.*}"
    v="${v//[^0-9]/}"
    echo "$(( 10#${v:-0} ))"   # 10# forces base 10 — a leading zero would be read as octal
}

# paint <green|yellow|red|grey|dim> <text> → the text in that colour, or plain when NO_COLOR is set
paint() {
    if [ -n "${NO_COLOR:-}" ]; then
        printf '%s' "$2"
        return
    fi
    # Fixed 256-colour shades, lighter than most themes' basic green, yellow and red.
    local code
    case "$1" in
        green)  code="38;5;114" ;;
        yellow) code="38;5;221" ;;
        red)    code="38;5;203" ;;
        grey)   code="38;5;242" ;;
        *)      code=2 ;;
    esac
    printf '\e[%sm%s\e[0m' "$code" "$2"
}

# display_width <text> → terminal columns: colour codes take none, the 🌿 emoji takes two
display_width() {
    local visible="${1//$'\e['*([0-9;])m/}"
    local narrow="${visible//🌿/}"
    echo $(( ${#visible} * 2 - ${#narrow} ))
}

# shorten <text> <max columns> → text cut to max columns, ending in "…" when cut
shorten() {
    local text="$1" max="$2"
    if [ "${#text}" -le "$max" ]; then
        echo "$text"
    else
        echo "${text:0:max-1}…"
    fi
}

# format_tokens <count> → "500k", or "1M" for whole millions
format_tokens() {
    local tokens="$1"
    if [ "$tokens" -ge 1000000 ] && [ $(( tokens % 1000000 )) -eq 0 ]; then
        echo "$(( tokens / 1000000 ))M"
    else
        echo "$(( tokens / 1000 ))k"
    fi
}

# Prints the auto-compact window candidates, one token count per line, in Claude Code's
# precedence order: CLAUDE_CODE_AUTO_COMPACT_WINDOW, settings files (a per-model window before
# the top-level key), "auto" (400k on models with a native 1M window), the full window. The
# --autocompact flag and a window Claude Code raised for one conversation are not visible here.
# Needs J_MODEL_ID, J_PROJECT_DIR and CTX_SIZE set by the caller.
compact_window_candidates() {
    local env_window="${CLAUDE_CODE_AUTO_COMPACT_WINDOW:-}"
    case "$env_window" in
        *[kK]) echo $(( $(num "${env_window%?}") * 1000 )) ;;
        *M)    echo $(( $(num "${env_window%?}") * 1000000 )) ;;
        ?*)    num "$env_window" ;;
    esac
    local settings_files=() file
    for file in /etc/claude-code/managed-settings.json \
                ${J_PROJECT_DIR:+"$J_PROJECT_DIR/.claude/settings.local.json"} \
                ${J_PROJECT_DIR:+"$J_PROJECT_DIR/.claude/settings.json"} \
                "${CLAUDE_CONFIG_DIR:-$HOME/.claude}/settings.json"; do
        [ -f "$file" ] && settings_files+=("$file")
    done
    if [ ${#settings_files[@]} -gt 0 ]; then
        jq -rn --arg model "$J_MODEL_ID" \
            'inputs | (.modelSettings?[$model]?.autoCompactWindow // empty), (.autoCompactWindow // empty)' \
            "${settings_files[@]}" 2>/dev/null
    fi
    echo 400000
    echo "$CTX_SIZE"
}

# make_bar <percent> → sets BAR_LEVEL (green, yellow or red) and BAR_STR (6-block bar)
make_bar() {
    local pct; pct="$(num "$1")"
    [ "$pct" -gt 100 ] && pct=100
    # The nearest of 6 blocks, so the bar matches the percentage; any use above 0% shows one block.
    local filled=$(( (pct * 6 + 50) / 100 ))
    [ "$pct" -gt 0 ] && [ $filled -eq 0 ] && filled=1
    local empty=$(( 6 - filled ))
    BAR_STR=""
    local i
    for ((i=0; i<filled; i++)); do BAR_STR+="▓"; done
    for ((i=0; i<empty;  i++)); do BAR_STR+="░"; done
    if   [ "$pct" -lt 60 ]; then BAR_LEVEL="green"
    elif [ "$pct" -lt 90 ]; then BAR_LEVEL="yellow"
    else                         BAR_LEVEL="red"
    fi
}

# metric_part <label> <detail> <level> <bar> <percent> <tail> → "label: detail bar percent% tail",
# with the filled bar blocks and percentage in the level's colour and the empty blocks grey; an
# empty detail, bar or tail is left out.
metric_part() {
    local label="$1" detail="$2" level="$3" bar="$4" percent="$5" tail="$6"
    local text
    text="$(paint dim "$label:")"
    [ -n "$detail" ] && text+=" $detail"
    if [ -n "$bar" ]; then
        text+=" $(paint "$level" "${bar//░/}")$(paint grey "${bar//▓/}")"
    fi
    text+=" $(paint "$level" "${percent}%")"
    [ -n "$tail" ] && text+=" $tail"
    echo "$text"
}

# build_line <branch text> <long labels: 1|0> <with bars: 1|0> <with weekly: 1|0> <with duration: 1|0>
# → the status line. Reads the parts the main script computes before calling it.
build_line() {
    local branch="$1" long_labels="$2" with_bars="$3" with_weekly="$4" with_duration="$5"
    local parts=() line="" part ctx_bar="" block_bar="" week_bar=""
    local model_part="$MODEL_PART_SHORT" ctx_label="CTX" week_label="WK"
    if [ "$long_labels" = 1 ]; then
        model_part="$MODEL_PART_LONG" ctx_label="Context" week_label="Week"
    fi
    if [ "$with_bars" = 1 ] && [ "$STATUSLINE_BARS" = 1 ]; then
        ctx_bar="$CTX_BAR" block_bar="$BLOCK_BAR" week_bar="$WEEK_BAR"
    fi
    [ -n "$BRANCH" ] && parts+=("🌿 $branch$DIRTY")
    [ -n "$model_part" ] && parts+=("$model_part")
    parts+=("$(metric_part "$ctx_label" "$CTX_DETAIL" "$CTX_LEVEL" "$ctx_bar" "$CTX_PERCENT" "")")
    if [ -n "$BLOCK_PCT" ]; then
        parts+=("$(metric_part 5h "" "$BLOCK_LEVEL" "$block_bar" "$BLOCK_PCT" "$BLOCK_TAIL")")
    fi
    if [ "$with_weekly" = 1 ] && [ -n "$WEEK_PCT" ]; then
        parts+=("$(metric_part "$week_label" "" "$WEEK_LEVEL" "$week_bar" "$WEEK_PCT" "$WEEK_TAIL")")
    fi
    if [ "$with_duration" = 1 ] && [ -n "$DURATION_STR" ]; then
        if [ "$long_labels" = 1 ]; then
            parts+=("$(paint dim "Session:") $DURATION_STR")
        else
            parts+=("$(paint dim "⏱ $DURATION_STR")")
        fi
    fi
    for part in "${parts[@]}"; do
        [ -z "$line" ] && line="$part" || line="$line$SEPARATOR$part"
    done
    echo "$line"
}

# ── Read JSON input from stdin ────────────────────────────────────────────────
JSON=$(cat)

# ── Parse all stdin fields in a single jq call ───────────────────────────────
# Joined on US (0x1f), not "|": a "|" in a branch path or model name would shift
# every field. US is non-whitespace so read preserves empty fields (absent
# rate_limits, which only Pro, Max and Ultra subscribers receive).
IFS=$'\x1f' read -r J_MODEL_DISPLAY J_MODEL_RAW J_MODEL_ID J_EFFORT J_CTX_PCT J_CTX_SIZE J_CTX_TOKENS J_DURATION \
    J_CWD J_PROJECT_DIR J_RL_5H_PCT J_RL_5H_RESET J_RL_7D_PCT J_RL_7D_RESET \
    < <(echo "$JSON" | jq -r '[
        (if .model | type == "object" then .model.display_name // "" else "" end),
        (if .model | type == "string" then .model else "" end),
        (if .model | type == "object" then .model.id // "" else .model // "" end),
        (.effort.level // ""),
        (.context_window.used_percentage // 0 | tostring | split(".")[0]),
        (.context_window.context_window_size // 0),
        (.context_window.total_input_tokens // (.context_window.current_usage // {}
            | (.input_tokens // 0) + (.cache_creation_input_tokens // 0) + (.cache_read_input_tokens // 0))),
        (.cost.total_duration_ms // ""),
        (.workspace.current_dir // ""),
        (.workspace.project_dir // ""),
        (.rate_limits.five_hour.used_percentage // ""),
        (.rate_limits.five_hour.resets_at // ""),
        (.rate_limits.seven_day.used_percentage // ""),
        (.rate_limits.seven_day.resets_at // "")
    ] | join("\u001f")' 2>/dev/null)

# ── Model ─────────────────────────────────────────────────────────────────────
MODEL="$J_MODEL_DISPLAY"
MODEL=$(echo "$MODEL" | sed 's/Default (\(.*\))/\1/' | sed 's/Claude //' | sed 's/ (.*//')
[ -z "$MODEL" ] && MODEL="$J_MODEL_RAW"
if [[ "$MODEL" =~ ^claude-([a-z]+)-([0-9]+)-([0-9]+) ]]; then
    MODEL="${BASH_REMATCH[1]^} ${BASH_REMATCH[2]}.${BASH_REMATCH[3]}"
fi
# strip control bytes — model name comes from untrusted JSON (terminal OSC injection)
MODEL="${MODEL//[$'\x01'-$'\x1f'$'\x7f']/}"
MODEL_SHORT="${MODEL/Sonnet /Snt }"

# ── Effort level (absent when the model does not support effort) ─────────────
EFFORT_LONG="" EFFORT_SHORT=""
case "$J_EFFORT" in
    low)    EFFORT_LONG="low"    EFFORT_SHORT="lo" ;;
    medium) EFFORT_LONG="medium" EFFORT_SHORT="md" ;;
    high)   EFFORT_LONG="high"   EFFORT_SHORT="hi" ;;
    xhigh)  EFFORT_LONG="xhigh"  EFFORT_SHORT="xh" ;;
    max)    EFFORT_LONG="max"    EFFORT_SHORT="mx" ;;
esac

# ── Context window ────────────────────────────────────────────────────────────
# used_percentage counts against the auto-compact window, so a full bar means compaction is near.
CTX_TOKENS="$(num "${J_CTX_TOKENS:-0}")"
CTX_SIZE="$(num "${J_CTX_SIZE:-0}")"
CTX_PERCENT="$(num "${J_CTX_PCT:-0}")"

# The shown window is the first candidate that reproduces Claude Code's used_percentage, so
# window and percentage always agree. With no match, the window is estimated from the percentage.
CTX_WINDOW_LABEL=""
if [ "$CTX_SIZE" -gt 0 ]; then
    FIRST_WINDOW="" MATCHED_WINDOW=""
    while read -r candidate; do
        window="$(num "$candidate")"
        [ "$window" -lt 100000 ] && window=100000        # Claude Code's minimum window
        [ "$window" -gt "$CTX_SIZE" ] && window="$CTX_SIZE"
        [ -z "$FIRST_WINDOW" ] && FIRST_WINDOW="$window"
        floor_percent=$(( CTX_TOKENS * 100 / window ))
        rounded_percent=$(( (CTX_TOKENS * 200 / window + 1) / 2 ))
        if [ "$CTX_PERCENT" -eq "$floor_percent" ] || [ "$CTX_PERCENT" -eq "$rounded_percent" ]; then
            MATCHED_WINDOW="$window"
            break
        fi
    done < <(compact_window_candidates)
    if [ -n "$MATCHED_WINDOW" ]; then
        CTX_WINDOW_LABEL=" / $(format_tokens "$MATCHED_WINDOW")"
    elif [ "$CTX_PERCENT" -gt 0 ] && [ "$CTX_TOKENS" -gt 0 ]; then
        CTX_WINDOW_LABEL=" / ~$(format_tokens $(( (CTX_TOKENS * 100 / CTX_PERCENT + 5000) / 10000 * 10000 )))"
    else
        CTX_WINDOW_LABEL=" / $(format_tokens "$FIRST_WINDOW")"
    fi
fi

make_bar "$CTX_PERCENT"
CTX_BAR="$BAR_STR" CTX_LEVEL="$BAR_LEVEL"
CTX_DETAIL="$(format_tokens "$CTX_TOKENS")$CTX_WINDOW_LABEL"

# ── Session duration ──────────────────────────────────────────────────────────
# How long this session has been open; restarts at 0 after /clear.
DURATION_STR=""
if [ -n "$J_DURATION" ] && [ "$J_DURATION" != "0" ] && [ "$J_DURATION" != "null" ]; then
    DURATION_STR=$(format_remaining $(( $(num "$J_DURATION") / 1000 )))
fi

# ── Git branch ────────────────────────────────────────────────────────────────
# Empty outside a git repository; "@<short sha>" on a detached HEAD.
CWD="$J_CWD"
BRANCH="" DIRTY=""
if [ -n "$CWD" ] && [ -d "$CWD" ]; then
    BRANCH=$(git -C "$CWD" --no-optional-locks symbolic-ref --short HEAD 2>/dev/null)
    if [ -z "$BRANCH" ]; then
        DETACHED_SHA=$(git -C "$CWD" --no-optional-locks rev-parse --short HEAD 2>/dev/null)
        [ -n "$DETACHED_SHA" ] && BRANCH="@$DETACHED_SHA"
    fi
    if [ -n "$BRANCH" ]; then
        if git -C "$CWD" --no-optional-locks diff --quiet HEAD 2>/dev/null; then
            [ -n "$(git -C "$CWD" --no-optional-locks ls-files --others --exclude-standard 2>/dev/null)" ] && DIRTY="★"
        else
            DIRTY="★"
        fi
    fi
fi

# ── Quotas (native stdin rate_limits) ─────────────────────────────────────────
# An empty BLOCK_PCT or WEEK_PCT leaves that quota out of the line.
BLOCK_PCT="" WEEK_PCT=""
NOW=$(date +%s)

# A reset moment already in the past means the window rolled over → usage back to 0%.
if [ -n "$J_RL_5H_PCT" ] && [ "$J_RL_5H_PCT" != "null" ]; then
    BLOCK_PCT="$(num "$J_RL_5H_PCT")" BLOCK_TAIL=""
    if [ -n "$J_RL_5H_RESET" ] && [ "$J_RL_5H_RESET" != "null" ]; then
        SESS_EPOCH="$(num "$J_RL_5H_RESET")"
        if [ "$SESS_EPOCH" -gt "$NOW" ]; then
            # The space after ↻ is needed: some fonts draw the arrow wider than one column.
            BLOCK_TAIL="$(paint dim "↻ $(format_remaining $(( SESS_EPOCH - NOW )))")"
        else
            BLOCK_PCT=0
        fi
    fi
    make_bar "$BLOCK_PCT"
    BLOCK_LEVEL="$BAR_LEVEL" BLOCK_BAR="$BAR_STR"
fi

if [ "$STATUSLINE_SHOW_WEEKLY" = "1" ] && [ -n "$J_RL_7D_PCT" ] && [ "$J_RL_7D_PCT" != "null" ]; then
    WEEK_PCT="$(num "$J_RL_7D_PCT")" WEEK_TAIL=""
    if [ -n "$J_RL_7D_RESET" ] && [ "$J_RL_7D_RESET" != "null" ]; then
        WEEK_EPOCH="$(num "$J_RL_7D_RESET")"
        if [ "$WEEK_EPOCH" -gt "$NOW" ]; then
            # GNU date -d @epoch || BSD date -r epoch
            WEEK_RESET_LABEL=$(tz_date "$STATUSLINE_TIMEZONE" -d "@$WEEK_EPOCH" +"%a %I:%M %p" 2>/dev/null \
                || tz_date "$STATUSLINE_TIMEZONE" -r "$WEEK_EPOCH" +"%a %I:%M %p" 2>/dev/null)
            [ -n "$WEEK_RESET_LABEL" ] && WEEK_TAIL="$(paint dim "↻ $WEEK_RESET_LABEL")"
        else
            WEEK_PCT=0
        fi
    fi
    make_bar "$WEEK_PCT"
    WEEK_LEVEL="$BAR_LEVEL" WEEK_BAR="$BAR_STR"
fi

# ── Assemble ──────────────────────────────────────────────────────────────────
MODEL_PART_LONG="$MODEL" MODEL_PART_SHORT="$MODEL_SHORT"
if [ -n "$MODEL" ] && [ -n "$EFFORT_LONG" ]; then
    MODEL_PART_LONG="$MODEL / $EFFORT_LONG" MODEL_PART_SHORT="$MODEL_SHORT / $EFFORT_SHORT"
fi
SEPARATOR=" $(paint dim "│") "

# Claude Code cuts a line wider than COLUMNS - 4 with "…". Each level below drops more; the
# first level where the branch fits whole, or shortened to at least its minimum, is printed.
if [[ "$COLUMNS" =~ ^[0-9]+$ ]]; then
    MAX_WIDTH=$(( COLUMNS - 4 - $(num "$STATUSLINE_RESERVE") ))
    LINE=""
    # Long labels need room for the whole branch; every later level uses the short labels.
    #        long-labels bars weekly duration branch-min
    for level in "1 1 1 1 whole" "0 1 1 1 16" "0 1 1 0 16" "0 0 1 0 16" "0 0 0 0 16" "0 0 0 0 8"; do
        read -r long_labels with_bars with_weekly with_duration branch_min <<< "$level"
        [ "$branch_min" = whole ] && branch_min="${#BRANCH}"
        rest_line="$(build_line "" "$long_labels" "$with_bars" "$with_weekly" "$with_duration")"
        room=$(( MAX_WIDTH - $(display_width "$rest_line") ))
        if [ "${#BRANCH}" -le "$room" ] || [ "$room" -ge "$branch_min" ]; then
            LINE="$(build_line "$(shorten "$BRANCH" "$room")" "$long_labels" "$with_bars" "$with_weekly" "$with_duration")"
            break
        fi
    done
    # Nothing fits: print the shortest form and let Claude Code cut it.
    [ -z "$LINE" ] && LINE="$(build_line "$(shorten "$BRANCH" 8)" 0 0 0 0)"
else
    LINE="$(build_line "$(shorten "$BRANCH" 30)" 1 1 1 1)"
fi

echo "$LINE"
