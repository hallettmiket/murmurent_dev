#!/usr/bin/env bash
# Hook handler invoked by Claude Code on subagent lifecycle events.
# Writes one ANSI-coloured line per event to ~/.murmurent/agents.log so a
# `tail -F` pane (the BR quadrant of the murmurent VSCode layout) can show
# live "who is doing what" without flooding the user with raw tool
# transcripts.
#
# Wired up via .claude/settings.json:
#   PreToolUse(Agent) → "<agent>: starting — <description>"
#   SubagentStop      → "<agent>: done"
#   SubagentStart     → nothing logged; when a spoken language is set, tells
#                       the subagent to write its "Aloud:" line in it (#279)
#
# Spoken verdicts: when ~/.murmurent/speak exists, each SubagentStop line is
# also read aloud, one voice per agent. Two engines: Piper (neural voices,
# Mac and Linux, installed by scripts/install_piper_voices.sh) is used when
# the `piper` command and its voices are present; else the macOS `say`
# command; else Linux `spd-say`. The file is both the on switch and the voice
# table: empty means the defaults below; a line "<agent> <voice>" overrides
# one agent, a line "engine say|piper|spd-say" forces an engine, and
# "speed <n>" / "noise <n>" tune Piper (see PIPER_SPEED_DEFAULT below), and
# "language <code>" (a Piper language code such as fr_FR; set with
# `murmurent config speak-language`) makes every agent write and speak its
# "Aloud:" line in that language, with one voice for that language from the
# table in language_voice below; a "voice <name>" line replaces that voice.
# MURMURENT_SPEAK=0 mutes everything for one session; MURMURENT_SPEAK=1 turns
# it on without the file. The main session never speaks: only a dispatched
# subagent carries an agent type, and nothing else reaches this branch.
#
# Input: JSON on stdin from the CC hook runner. We use jq if present
# (clean) and fall back to a python one-liner so the hook still works
# on machines without jq. Output to stderr is what CC may surface to
# the user; we keep it silent on success and only complain on parse
# failure so the hook itself is invisible.

set -euo pipefail
LOG="${MURMURENT_AGENT_LOG:-$HOME/.murmurent/agents.log}"
mkdir -p "$(dirname "$LOG")"
touch "$LOG"

# Read stdin once into a variable — we may parse several fields out of
# the same JSON blob.
INPUT="$(cat || true)"
[[ -z "$INPUT" ]] && exit 0

# Debug: when MURMURENT_AGENT_HOOK_DEBUG=1, dump the raw payload + an
# "EVENT" marker so we can see what fields each hook event provides.
# Off by default — flip on to investigate schema drift.
if [[ "${MURMURENT_AGENT_HOOK_DEBUG:-0}" == "1" ]]; then
    DEBUG_LOG="${MURMURENT_AGENT_HOOK_DEBUG_LOG:-$HOME/.murmurent/agents_debug.log}"
    mkdir -p "$(dirname "$DEBUG_LOG")"
    {
        echo "=== $(date '+%H:%M') ==="
        echo "$INPUT"
        echo
    } >> "$DEBUG_LOG"
fi

# Tiny JSON getter. Prefers jq; falls back to a Python one-liner that
# tolerates missing keys (returns empty string).
get() {
    local key="$1"
    if command -v jq >/dev/null 2>&1; then
        echo "$INPUT" | jq -r --arg k "$key" '. | getpath($k | split(".")) // ""' 2>/dev/null
    else
        echo "$INPUT" | /usr/bin/python3 -I -c "
import json, sys
try:
    d = json.loads(sys.stdin.read())
    for part in '$key'.split('.'):
        d = d.get(part, '') if isinstance(d, dict) else ''
    print(d if d is not None else '')
except Exception:
    print('')
"
    fi
}

# Which system and model every real run happened on (rules/optional_helpers.md,
# "Which agent works where"). One tab-separated line per SubagentStop in
# ~/.murmurent/agent_runs.tsv: date, system, model, agent, first word of the
# verdict. The system is MURMURENT_HARNESS when set (Antigravity and Faraday
# set it in their launchers), else claude_code when Claude Code's own marker
# is in the environment, else unknown. The model comes from the hook payload
# when it carries one. scripts/harness_matrix.py reads the file.
record_run() {
    local agent="$1" msg="$2" runs harness model verdict
    runs="${MURMURENT_AGENT_RUNS:-$HOME/.murmurent/agent_runs.tsv}"
    harness="${MURMURENT_HARNESS:-}"
    [[ -z "$harness" && -n "${CLAUDECODE:-}" ]] && harness="claude_code"
    [[ -z "$harness" ]] && harness="unknown"
    model="$(get model)"
    [[ -z "$model" ]] && model="$(get tool_input.model)"
    [[ -z "$model" ]] && model="unknown"
    verdict="$(printf '%s' "$msg" | sed -E 's/^[[:space:]]*[*_`]*//' | awk '{print $1}' | tr -d ':*_`,.' )"
    mkdir -p "$(dirname "$runs")"
    printf '%s\t%s\t%s\t%s\t%s\n' "$(date '+%Y-%m-%d')" "$harness" "$model" "$agent" "${verdict:-?}" >> "$runs"
}

EVENT="$(get hook_event_name)"
TOOL="$(get tool_name)"

# Agent name lives in different fields depending on the event:
#   PreToolUse(Agent) → tool_input.subagent_type
#   SubagentStop      → agent_type
# Plus the agent's final message (only on SubagentStop) so the "done"
# line can echo the agent in its own voice instead of a bare "done".
#
# There is deliberately NO generic "agent" fallback. If neither field
# resolves, the event did not come from a genuinely-dispatched subagent
# (e.g. a main-context message, or a payload without an agent type). Writing
# a nameless "agent: <whatever the main loop last said>" line is the exact
# "fake out" the dashboard must never show — a real subagent always carries
# its type. When we cannot name the agent, we skip the line entirely (below),
# rather than inventing one.
AGENT="$(get tool_input.subagent_type)"
[[ -z "$AGENT" ]] && AGENT="$(get agent_type)"

DESC="$(get tool_input.description)"
LAST_MSG="$(get last_assistant_message)"

# A subagent may return its report through a SubagentHandback tool call
# rather than a plain text message. last_assistant_message then holds only
# the agent's closing words, if any (Claude Code 2.1.271 and later), or is
# empty, so the line, the spoken verdict and the count of runs would carry
# the wrong words or a bare "done". The report is the message of the agent's
# last SubagentHandback call in its own transcript, and it wins whenever the
# transcript holds one. With no handback, last_assistant_message stands, and
# only when that is empty too is the agent's last text message used.
#   verdict_from_transcript <path> handback   the last handback message, or nothing
#   verdict_from_transcript <path> any        that, else the last text message
verdict_from_transcript() {
    local path="$1" mode="${2:-any}"
    [[ -n "$path" && -f "$path" ]] || return 0
    /usr/bin/python3 -I - "$path" "$mode" <<'PY' 2>/dev/null
import json, sys
best = ""
handback = ""
for line in open(sys.argv[1], encoding="utf-8", errors="replace"):
    try:
        d = json.loads(line)
    except ValueError:
        continue
    m = d.get("message") if isinstance(d.get("message"), dict) else None
    if not m or m.get("role") != "assistant":
        continue
    c = m.get("content")
    if isinstance(c, str):
        if c.strip():
            best = c
        continue
    for part in c or []:
        if not isinstance(part, dict):
            continue
        if part.get("type") == "tool_use" and part.get("name") == "SubagentHandback":
            txt = str((part.get("input") or {}).get("message") or "")
            if txt.strip():
                best = txt
                handback = txt
        elif part.get("type") == "text" and str(part.get("text") or "").strip():
            best = part["text"]
print(handback if sys.argv[2] == "handback" else best)
PY
}

if [[ "$EVENT" == "SubagentStop" ]]; then
    AGENT_TRANSCRIPT="$(get agent_transcript_path)"
    if [[ -z "$AGENT_TRANSCRIPT" ]]; then
        # Derive it: <session transcript dir>/<session id>/subagents/agent-<id>.jsonl
        SESSION_T="$(get transcript_path)"; AGENT_ID="$(get agent_id)"
        if [[ -n "$SESSION_T" && -n "$AGENT_ID" ]]; then
            AGENT_TRANSCRIPT="$(dirname "$SESSION_T")/$(basename "${SESSION_T%.jsonl}")/subagents/agent-${AGENT_ID}.jsonl"
        fi
    fi
    HANDBACK_MSG="$(verdict_from_transcript "$AGENT_TRANSCRIPT" handback)"
    if [[ -n "$(printf '%s' "$HANDBACK_MSG" | tr -d '[:space:]')" ]]; then
        LAST_MSG="$HANDBACK_MSG"
    elif [[ -z "$(printf '%s' "$LAST_MSG" | tr -d '[:space:]')" ]]; then
        LAST_MSG="$(verdict_from_transcript "$AGENT_TRANSCRIPT" any)"
    fi
fi

# Deterministic colour per agent name. Hash the name → 1 of N ANSI
# palette entries. Same agent always gets the same colour across runs,
# which is the whole point of the dashboard.
PALETTE=(32 33 34 35 36 91 92 93 94 95 96)
HASH=$(printf '%s' "$AGENT" | cksum | awk '{print $1}')
COLOR=${PALETTE[$(( HASH % ${#PALETTE[@]} ))]}

# Include the date, not just HH:MM — the dashboard shows a "today / yesterday /
# Jul 10" day label so days-old activity doesn't read as if it just happened.
# The parser (snapshot._AGENT_LINE_RE) still accepts old time-only lines.
ts="$(date '+%Y-%m-%d %H:%M')"

# ---------------------------------------------------------------------------
# Spoken verdicts
# ---------------------------------------------------------------------------

SPEAK_FILE="${MURMURENT_SPEAK_FILE:-$HOME/.murmurent/speak}"

# The default voice per agent. Each is a distinct, natural English voice on a
# stock macOS install (`say -v '?'` lists them), so you know who finished
# without looking. Override any of them with a line in $SPEAK_FILE.
default_voice() {
    case "$1" in
        adversary)         echo "Tessa" ;;
        conscience)        echo "Moira" ;;
        judge)             echo "Daniel" ;;
        bookworm)          echo "Karen" ;;
        oracle)            echo "Samantha" ;;
        lab_oracle)        echo "Shelley" ;;
        blacksmith)        echo "Fred" ;;
        artist)            echo "Flo" ;;
        teacher)           echo "Grandpa" ;;
        scribe)            echo "Reed" ;;
        lawyer)            echo "Aman" ;;
        millwright)        echo "Eddy" ;;
        centre_millwright) echo "Rocko" ;;
        registrar)         echo "Sandy" ;;
        security_guard)    echo "Rishi" ;;
        inspector)         echo "Ralph" ;;
        *)                 echo "" ;;        # the system default voice
    esac
}

# The default Piper voice per agent (scripts/install_piper_voices.sh fetches
# them into $VOICES_DIR). Each is a distinct single-speaker English voice,
# chosen for being easy to follow: "high" quality where one exists, and none
# of the voices that listeners found hard to understand (#272).
VOICES_DIR="${MURMURENT_VOICES_DIR:-$HOME/.murmurent/voices}"
default_piper_voice() {
    case "$1" in
        teacher)           echo "en_US-lessac-high" ;;
        judge)             echo "en_US-ryan-high" ;;
        adversary)         echo "en_GB-cori-high" ;;
        scribe)            echo "en_US-ljspeech-high" ;;
        bookworm)          echo "en_GB-southern_english_female-low" ;;
        conscience)        echo "en_GB-jenny_dioco-medium" ;;
        oracle)            echo "en_US-amy-medium" ;;
        lab_oracle)        echo "en_US-kristin-medium" ;;
        blacksmith)        echo "en_US-hfc_male-medium" ;;
        artist)            echo "en_US-hfc_female-medium" ;;
        lawyer)            echo "en_GB-alan-medium" ;;
        millwright)        echo "en_US-john-medium" ;;
        centre_millwright) echo "en_US-bryce-medium" ;;
        registrar)         echo "en_US-joe-medium" ;;
        security_guard)    echo "en_GB-northern_english_male-medium" ;;
        inspector)         echo "en_US-kusal-medium" ;;
        *)                 echo "en_US-lessac-medium" ;;
    esac
}

# Spoken language (#279). One row per language murmurent knows how to voice:
# the Piper language code, the language's English name (what the agent is
# told to write in), the Piper voice every agent shares in that language
# (few languages have fifteen voices, so agents are told apart by name, not
# voice), and the Mac `say` voice shipped for it. English keeps the per-agent
# tables above. `murmurent config speak-language` and
# scripts/install_piper_voices.sh read this table from here, so the three can
# never disagree. A language not listed still works when a "voice" line in
# $SPEAK_FILE names a Piper voice for it.
language_voice() {
    case "$1" in
        fr_FR) echo "French|fr_FR-siwis-medium|Thomas" ;;
        de_DE) echo "German|de_DE-thorsten-high|Anna" ;;
        es_ES) echo "Spanish|es_ES-davefx-medium|Mónica" ;;
        es_MX) echo "Spanish|es_MX-claude-high|Paulina" ;;
        it_IT) echo "Italian|it_IT-paola-medium|Alice" ;;
        pt_BR) echo "Portuguese|pt_BR-faber-medium|Luciana" ;;
        pt_PT) echo "Portuguese|pt_PT-tugão-medium|Joana" ;;
        nl_NL) echo "Dutch|nl_NL-pim-medium|Xander" ;;
        nl_BE) echo "Dutch|nl_BE-nathalie-medium|Ellen" ;;
        sv_SE) echo "Swedish|sv_SE-nst-medium|Alva" ;;
        da_DK) echo "Danish|da_DK-talesyntese-medium|Sara" ;;
        no_NO) echo "Norwegian|no_NO-talesyntese-medium|Nora" ;;
        fi_FI) echo "Finnish|fi_FI-harri-medium|Satu" ;;
        pl_PL) echo "Polish|pl_PL-gosia-medium|Zosia" ;;
        cs_CZ) echo "Czech|cs_CZ-jirka-medium|Zuzana" ;;
        hu_HU) echo "Hungarian|hu_HU-anna-medium|Tünde" ;;
        ro_RO) echo "Romanian|ro_RO-mihai-medium|Ioana" ;;
        el_GR) echo "Greek|el_GR-rapunzelina-medium|Melina" ;;
        tr_TR) echo "Turkish|tr_TR-dfki-medium|Yelda" ;;
        ru_RU) echo "Russian|ru_RU-irina-medium|Milena" ;;
        uk_UA) echo "Ukrainian|uk_UA-ukrainian_tts-medium|Lesya" ;;
        ca_ES) echo "Catalan|ca_ES-upc_ona-medium|Montse" ;;
        he_IL) echo "Hebrew|he_IL-saspeech-medium|Carmit" ;;
        ar_JO) echo "Arabic|ar_JO-kareem-medium|Majed" ;;
        hi_IN) echo "Hindi|hi_IN-priyamvada-medium|Lekha" ;;
        zh_CN) echo "Chinese|zh_CN-huayan-medium|Tingting" ;;
        ja_JP) echo "Japanese|ja_JP-hi_fi_captain-medium|Kyoko" ;;
        ko_KR) echo "Korean|ko_KR-kss-medium|Yuna" ;;
        vi_VN) echo "Vietnamese|vi_VN-vais1000-medium|Linh" ;;
        *)     echo "" ;;
    esac
}

# The spoken language: the "language" line in $SPEAK_FILE, or English (empty)
# when there is none or it names English.
speak_language() {
    local l
    l="$(speak_setting language)"
    case "$l" in ""|en|en_*|english|English) echo "" ;; *) echo "$l" ;; esac
}

# The one voice every agent uses in the spoken language: the "voice" line in
# $SPEAK_FILE if there is one, else the table's voice for the language. Empty
# for English, and for an unknown language with no "voice" line.
language_piper_voice() {
    local lang v
    lang="$(speak_language)"; [[ -n "$lang" ]] || return 0
    v="$(speak_setting voice)"
    [[ -n "$v" ]] && { printf '%s' "$v"; return 0; }
    language_voice "$lang" | cut -d'|' -f2
}

# Piper's own defaults are fast and breathy enough that some voices slur.
# Verdicts are read 15% slower with less noise; "speed" and "noise" lines in
# $SPEAK_FILE change that (speed 1.0 is Piper's pace, larger is slower;
# noise 0.667 is Piper's default, smaller is cleaner).
PIPER_SPEED_DEFAULT=1.15
PIPER_NOISE_DEFAULT=0.4

# A line "<key> <value>" from $SPEAK_FILE, last one wins; empty if none.
speak_setting() {
    local key="$1" line
    [[ -f "$SPEAK_FILE" ]] || return 0
    line="$(grep -E "^[[:space:]]*${key}[[:space:]]+" "$SPEAK_FILE" 2>/dev/null | tail -n 1 || true)"
    [[ -n "$line" ]] && printf '%s' "$line" | sed -E "s/^[[:space:]]*${key}[[:space:]]+//; s/[[:space:]]*$//"
    return 0
}

# Which engine speaks: the "engine" line in $SPEAK_FILE if there is one, else
# piper when it is installed with its default voice, else say, else spd-say.
speak_engine() {
    local e
    e="$(speak_setting engine)"
    if [[ -n "$e" ]]; then echo "$e"; return 0; fi
    local probe
    probe="$(language_piper_voice)"; probe="${probe:-$(default_piper_voice _)}"
    if command -v piper >/dev/null 2>&1 && [[ -f "$VOICES_DIR/$probe".onnx ]]; then
        echo piper
    elif command -v say >/dev/null 2>&1; then
        echo say
    elif command -v spd-say >/dev/null 2>&1; then
        echo spd-say
    fi
}

# Something that plays a wav file: afplay on a Mac, else the usual Linux ones.
wav_player() {
    local p
    for p in afplay paplay aplay pw-play ffplay; do
        command -v "$p" >/dev/null 2>&1 && { echo "$p"; return 0; }
    done
}

# The voice for an agent: the override line in $SPEAK_FILE if there is one
# ("<agent> <voice name, may contain spaces>"), else the default for the
# engine in use.
voice_for() {
    local agent="$1" engine="$2" v
    v="$(speak_setting "$agent")"
    if [[ -n "$v" ]]; then printf '%s' "$v"; return 0; fi
    local lang
    lang="$(speak_language)"
    if [[ -n "$lang" ]]; then
        if [[ "$engine" == piper ]]; then language_piper_voice; else language_voice "$lang" | cut -d'|' -f3; fi
        return 0
    fi
    if [[ "$engine" == piper ]]; then default_piper_voice "$agent"; else default_voice "$agent"; fi
}

# Piper: synthesise to a temporary wav and play it. A voice is a model name in
# $VOICES_DIR or a path to an .onnx file. A voice with no model (for example
# a Mac `say` name left in the speak file) falls back to the agent's default
# Piper voice, then to the general default, then to silence.
speak_with_piper() {
    local agent="$1" voice="$2" text="$3" model player wav
    model="$voice"; [[ "$model" != *.onnx ]] && model="$VOICES_DIR/$model.onnx"
    if [[ ! -f "$model" ]]; then
        local lv
        lv="$(language_piper_voice)"
        if [[ -n "$lv" ]]; then
            # Another language: its voice or nothing. An English voice reading
            # French is worse than silence, and the installer fetches it.
            model="$VOICES_DIR/$lv.onnx"
        else
            model="$VOICES_DIR/$(default_piper_voice "$agent").onnx"
            [[ -f "$model" ]] || model="$VOICES_DIR/$(default_piper_voice _).onnx"
        fi
    fi
    [[ -f "$model" ]] || return 0
    player="$(wav_player)"; [[ -n "$player" ]] || return 0
    wav="$(mktemp "${TMPDIR:-/tmp}/murmurent_verdict.XXXXXX").wav"
    local speed noise
    speed="$(speak_setting speed)"; speed="${speed:-$PIPER_SPEED_DEFAULT}"
    noise="$(speak_setting noise)"; noise="${noise:-$PIPER_NOISE_DEFAULT}"
    printf '%s\n' "$text" | piper -m "$model" -f "$wav" \
        --length-scale "$speed" --noise-scale "$noise" --noise-w-scale 0.5 >/dev/null 2>&1 \
      || { rm -f "$wav"; return 0; }
    case "$player" in
        ffplay) ffplay -nodisp -autoexit -loglevel quiet "$wav" ;;
        *)      "$player" "$wav" ;;
    esac
    rm -f "$wav"
}

# Has this exact event been seen in the last minute? Keeps one stamp file per
# event under ~/.murmurent/.seen/<kind>/, and prunes stamps older than an
# hour, so a hook that fires twice for one event (two settings files, or a
# stop event delivered twice) logs and speaks it once.
seen_before() {
    local kind="$1" agent="$2" text="$3" dir key stamp
    dir="$HOME/.murmurent/.seen/$kind"; mkdir -p "$dir" 2>/dev/null || return 1
    key="$(printf '%s|%s' "$agent" "$text" | cksum | awk '{print $1}')"
    stamp="$dir/$key"
    # A stamp is a directory because mkdir is atomic: two copies of the same
    # event arriving in the same instant cannot both create it, so exactly one
    # goes through. A stamp older than a minute is a new event.
    if [[ -d "$stamp" ]]; then
        [[ -n "$(find "$stamp" -maxdepth 0 -mmin -1 2>/dev/null)" ]] && return 0
        rmdir "$stamp" 2>/dev/null || true     # an old stamp: this is a new event
    fi
    mkdir "$stamp" 2>/dev/null || return 0
    find "$dir" -mindepth 1 -maxdepth 1 -mmin +60 -exec rmdir {} + 2>/dev/null
    return 1
}

# Read "<agent>. <verdict>" aloud, in the background, one voice at a time.
# Returns at once so the hook never holds Claude Code up; a verdict that
# arrives while another is being spoken waits its turn rather than talking
# over it. Silent unless enabled (see the header), and on anything but a Mac.
speak_verdict() {
    local agent="$1" text="$2" full="${3:-}" voice clean name aloud lang
    [[ "${MURMURENT_SPEAK:-}" == "0" ]] && return 0
    [[ "${MURMURENT_SPEAK:-}" != "1" && ! -f "$SPEAK_FILE" ]] && return 0
    local engine
    engine="$(speak_engine)"
    [[ -n "$engine" ]] || return 0
    command -v "$engine" >/dev/null 2>&1 || return 0
    # The same verdict can arrive twice (the hook registered in two settings
    # files, or a stop event fired twice); say it once. One stamp per verdict,
    # so eight agents finishing together cannot overwrite each other's stamp.
    seen_before "spoken" "$agent" "$text" && return 0
    voice="$(voice_for "$agent" "$engine")"
    name="${agent//_/ }"
    # What is read: the agent's "Aloud:" line when it wrote one (plain English,
    # up to 100 words; see rules/headline_first.md), else the headline only
    # (the first sentence of the first line). Either way web addresses, file
    # paths, identifiers and markdown marks are removed: a verdict is a
    # sentence for the ear, and anything a person would need to read stays in
    # the log.
    aloud="$(printf '%s' "$full" | grep -m1 -E '^[[:space:]]*[*_]*Aloud:' | sed -E 's/^[[:space:]]*[*_]*Aloud:[*_]*[[:space:]]*//' || true)"
    clean="$(printf '%s' "${aloud:-$text}" | ALOUD="${aloud:+1}" /usr/bin/python3 -I -c '
import os, re, sys
t = sys.stdin.read().strip().splitlines()
t = t[0] if t else ""
t = re.sub(r"https?://\S+|www\.\S+", "", t)            # web addresses
t = re.sub(r"(?<![\w])~?/[\w./-]+", "", t)               # file paths
t = re.sub(r"\b(doi|pmid|arxiv)\s*:?\s*\S+", "", t, flags=re.I)
t = re.sub(r"[*_`#>\[\]()]", "", t)
if not os.environ.get("ALOUD"):
    m = re.match(r"(.+?[.!?])(\s|$)|(.+?)(\s+-\s+)", t)                # first sentence, before dashes become commas
    t = (m.group(1) or m.group(3)) if m else t
t = re.sub(r"\s*[—–]\s*|\s+-\s+", ", ", t)
t = re.sub(r"\s+", " ", t)
t = re.sub(r"\s*,(\s*,)+", ",", t)                                   # doubled commas
t = re.sub(r"\b(in|at|see|from|to|of|under|on)\s*([,.]|$)", r"\2", t)   # word left dangling by a removed path
t = re.sub(r"\s+([,.])", r"\1", t)                                  # space before punctuation
t = re.sub(r"\s+", " ", t).strip(" ,;:")
t = " ".join(t.split()[:100])                                        # at most 100 words
print(t if os.environ.get("ALOUD") else t[:200])
')"
    [[ -z "$clean" ]] && clean="done"
    (
        # One verdict at a time, whichever engine or player is talking. Eight
        # agents finishing in the same second must speak in turn, so the turn
        # is a lock directory (mkdir is atomic) that each speaker holds while
        # it talks; the others wait. A lock left by a speaker that died (its
        # pid is in the directory and no longer runs) is taken over.
        local lock="$HOME/.murmurent/.speak_lock" waited=0
        until mkdir "$lock" 2>/dev/null; do
            # The pid in the lock is the speaking subshell's own ($BASHPID): $$
            # would be the hook's pid, long gone, and every waiter would take
            # the lock while the previous voice was still talking.
            # Take over a lock only when its speaker is dead AND the lock is
            # older than any verdict can last: a waiter that read a pid just
            # as that speaker finished must not delete the lock the next
            # speaker has already taken.
            if [[ -f "$lock/pid" ]] && ! kill -0 "$(cat "$lock/pid" 2>/dev/null)" 2>/dev/null \
               && [[ -z "$(find "$lock" -maxdepth 0 -mmin -2 2>/dev/null)" ]]; then
                rm -rf "$lock"; continue
            fi
            sleep 0.3; waited=$(( waited + 1 ))
            # A verdict that has queued for two minutes is stale news; drop
            # it rather than read a backlog nobody can follow.
            [[ $waited -gt 400 ]] && exit 0
        done
        # The subshell's own pid (bash 3.2 on a Mac has no $BASHPID).
        sh -c 'echo $PPID' > "$lock/pid"
        trap 'rm -rf "$lock"' EXIT
        while pgrep -q -x 'say|spd-say|piper|afplay|paplay|aplay|pw-play|ffplay'; do sleep 0.3; done
        case "$engine" in
            piper)   speak_with_piper "$agent" "$voice" "$name. $clean" ;;
            spd-say) local lang_flag=(); lang="$(speak_language)"; [[ -n "$lang" ]] && lang_flag=(-l "${lang%%_*}")
                     if [[ -n "$voice" ]]; then spd-say -w "${lang_flag[@]}" -y "$voice" -- "$name. $clean"; else spd-say -w "${lang_flag[@]}" -- "$name. $clean"; fi ;;
            *)       if [[ -n "$voice" ]]; then say -v "$voice" -- "$name. $clean"; else say -- "$name. $clean"; fi ;;
        esac
    ) </dev/null >/dev/null 2>&1 &
    disown 2>/dev/null || true
}

# Compose one line per event. Truncate description to 100 chars so a
# verbose orchestrator prompt doesn't wrap and break the column.
case "$EVENT" in
    PreToolUse)
        # Only fire for the Agent tool — other tools share PreToolUse
        # but aren't agent events.
        [[ "$TOOL" != "Agent" ]] && exit 0
        # No subagent_type → not a real dispatch. Skip rather than log a
        # nameless line (see the AGENT-resolution note above).
        [[ -z "$AGENT" ]] && exit 0
        short="${DESC:0:100}"
        seen_before "started" "$AGENT" "$short" && exit 0
        # Trailing blank line keeps the BR pane visually airy — easier
        # to scan one event at a time than a dense wall of text.
        printf '\033[%sm[%s] %s: starting — %s\033[0m\n\n' \
            "$COLOR" "$ts" "$AGENT" "$short" >> "$LOG"
        ;;
    SubagentStart)
        # Nothing is logged (PreToolUse already wrote the "starting" line).
        # When a spoken language is set, tell the subagent before its first
        # prompt to write its "Aloud:" line in that language (#279). Claude
        # Code adds what is printed here to the subagent's context. Silent for
        # English and when spoken verdicts are off, so nothing changes then.
        [[ -z "$AGENT" ]] && exit 0
        [[ "${MURMURENT_SPEAK:-}" == "0" ]] && exit 0
        [[ "${MURMURENT_SPEAK:-}" != "1" && ! -f "$SPEAK_FILE" ]] && exit 0
        lang="$(speak_language)"
        [[ -n "$lang" ]] || exit 0
        lang_name="$(language_voice "$lang" | cut -d'|' -f1)"
        lang_name="${lang_name:-the language with code $lang}"
        printf '%s' "$lang_name" | /usr/bin/python3 -I -c '
import json, sys
name = sys.stdin.read()
ctx = ("Spoken verdicts on this machine are in " + name + ". Write your Aloud: line "
       "(the second line of your final reply, see rules/headline_first.md) in " + name +
       ", keeping the label Aloud: itself as it is. Everything else, headline included, "
       "stays as you would normally write it.")
print(json.dumps({"hookSpecificOutput": {"hookEventName": "SubagentStart", "additionalContext": ctx}}))
'
        ;;
    SubagentStop)
        # No agent_type → this stop did not come from a dispatched subagent,
        # so its last message is main-context text, not an agent verdict.
        # Skip it — logging it as "agent: …" is the fake-out we forbid.
        [[ -z "$AGENT" ]] && exit 0
        # Echo back the agent's own final message (truncated, newlines
        # collapsed) so the BR pane shows "<agent>: <summary in their
        # own voice>" instead of a bare "<agent>: done". Empty message
        # falls back to "done" so the line is never empty.
        msg=$(printf '%s' "$LAST_MSG" | tr '\n' ' ' | tr -s ' ')
        # Cap at 200 chars. Pairs with the "Headline first" rule
        # (rules/headline_first.md) which asks every agent to lead with
        # a single ≤200-char verdict line — so the cap rarely truncates
        # in practice.
        msg="${msg:0:200}"
        [[ -z "$msg" ]] && msg="done"
        seen_before "stopped" "$AGENT" "$msg" && exit 0
        printf '\033[%sm[%s] %s: %s\033[0m\n\n' \
            "$COLOR" "$ts" "$AGENT" "$msg" >> "$LOG"
        record_run "$AGENT" "$msg"
        speak_verdict "$AGENT" "$msg" "$LAST_MSG"
        ;;
    *)
        # Unrecognised event — log a single dim line so the user knows
        # we saw something but didn't know what to do with it. Helps
        # debug if CC adds new hook event names.
        printf '\033[90m[%s] (unhandled hook: %s)\033[0m\n\n' "$ts" "$EVENT" >> "$LOG"
        ;;
esac
