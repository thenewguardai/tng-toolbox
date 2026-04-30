#!/usr/bin/env bash
# ─────────────────────────────────────────────────────────────────
# common.sh — shared helpers for copilot plugin scripts.
# Sourced, never executed.
# ─────────────────────────────────────────────────────────────────

# Default storage location. Override via COPILOT_PLUGIN_LOGDIR.
: "${COPILOT_PLUGIN_LOGDIR:=${TMPDIR:-/tmp}/copilot-plugin}"

# CLAUDE_PLUGIN_ROOT is normally set by Claude Code; fall back to plugin
# root for direct script invocations and tests.
copilot_plugin_root() {
  if [[ -n "${CLAUDE_PLUGIN_ROOT:-}" ]]; then
    echo "$CLAUDE_PLUGIN_ROOT"
    return
  fi
  # scripts/lib/common.sh → plugin root is two levels up
  ( cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd )
}

copilot_jobs_dir() {
  printf '%s/jobs\n' "$COPILOT_PLUGIN_LOGDIR"
}

copilot_prompts_dir() {
  printf '%s/prompts\n' "$(copilot_plugin_root)"
}

# Locate the GitHub Copilot CLI binary.
# Note: `gh copilot` is a different product (the older suggest/explain
# extension); we deliberately don't fall back to it.
copilot_find_bin() {
  if [[ -n "${COPILOT_BIN:-}" && -x "${COPILOT_BIN}" ]]; then
    echo "$COPILOT_BIN"
    return
  fi
  if command -v copilot >/dev/null 2>&1; then
    command -v copilot
    return
  fi
  if command -v npm >/dev/null 2>&1; then
    local npm_bin
    npm_bin="$(npm prefix -g 2>/dev/null)/bin/copilot"
    if [[ -x "$npm_bin" ]]; then
      echo "$npm_bin"
      return
    fi
  fi
  echo ""
}

copilot_print_install_help() {
  cat <<'HELP'
GitHub Copilot CLI not found.

Install one of:
  npm install -g @github/copilot
  brew install github/copilot-cli/copilot

Then authenticate by setting one of (in precedence order):
  COPILOT_GITHUB_TOKEN
  GH_TOKEN
  GITHUB_TOKEN

Run /copilot:setup to verify installation and auth.
HELP
}

# 0 if any auth env var is present, 1 otherwise. Doesn't validate the token.
copilot_has_auth() {
  [[ -n "${COPILOT_GITHUB_TOKEN:-}" ]] && return 0
  [[ -n "${GH_TOKEN:-}" ]] && return 0
  [[ -n "${GITHUB_TOKEN:-}" ]] && return 0
  return 1
}

# Load a prompt template by basename (no extension). Substitutes {{KEY}}
# placeholders from the env. Echoes the prompt to stdout.
#
#   copilot_load_prompt review BASE=main FOCUS="auth flow"
copilot_load_prompt() {
  local name="$1"; shift
  local file
  file="$(copilot_prompts_dir)/${name}.md"
  if [[ ! -f "$file" ]]; then
    echo "copilot: prompt not found: $file" >&2
    return 1
  fi

  local content
  content="$(cat "$file")"

  # Apply key=value substitutions for any extra args.
  local kv key val
  for kv in "$@"; do
    key="${kv%%=*}"
    val="${kv#*=}"
    # Use bash parameter expansion for replacement (handles multi-line values).
    content="${content//\{\{${key}\}\}/${val}}"
  done

  printf '%s\n' "$content"
}

# Strip --wait and --background flags from an argv-style array. The slash
# command parses these for execution control; the companion script doesn't
# need them in its prompt construction.
copilot_strip_exec_flags() {
  local out=()
  for a in "$@"; do
    case "$a" in
      --wait|--background) ;;
      *) out+=("$a") ;;
    esac
  done
  printf '%s\n' "${out[@]+"${out[@]}"}"
}

# ─── Common Copilot CLI flag parser ─────────────────────────────
#
# Sets the following globals from the parsed args:
#   _MODEL              --model M | --model=M (default $COPILOT_MODEL)
#   _BASE               --base BASE | --base=BASE (review-style only)
#   _ADD_DIRS[]         --add-dir D (repeatable)
#   _RESUME             --resume[=VALUE]  ("" if unset, "LATEST_MARKER" for bare --resume,
#                                           else literal VALUE)
#   _CONTINUE           --continue (1 if set)
#   _NAME               -n NAME | --name NAME | --name=NAME
#   _EFFORT             --effort low|medium|high | --effort=...
#   _ALLOW_TOOLS[]      --allow-tool TOOL (repeatable)
#   _DENY_TOOLS[]       --deny-tool TOOL (repeatable)
#   _AVAILABLE_TOOLS[]  --available-tools T (repeatable)
#   _EXCLUDED_TOOLS[]   --excluded-tools T (repeatable)
#   _SHARE_GIST         --share-gist (1 if set)
#   _READ_ONLY          --read-only (1 if set; commands decide whether to honor)
#   _REMAINING[]        non-flag args (consumed by commands as prompt/focus/task)
#
# `--wait` and `--background` are silently dropped — they're slash-command-
# level execution controls, not Copilot CLI flags.
#
# IMPORTANT: --resume / --continue / --effort / -n / --name are documented
# as global Copilot CLI flags but the official programmatic-mode examples
# don't show them in use with -p. The companion passes them through; whether
# Copilot CLI honors them in programmatic mode depends on the installed
# version. We prefer to expose them rather than refuse them.
copilot_parse_common_flags() {
  _MODEL="${COPILOT_MODEL:-}"
  _BASE=""
  _ADD_DIRS=()
  _RESUME=""
  _CONTINUE=0
  _NAME=""
  _EFFORT=""
  _ALLOW_TOOLS=()
  _DENY_TOOLS=()
  _AVAILABLE_TOOLS=()
  _EXCLUDED_TOOLS=()
  _SHARE_GIST=0
  _READ_ONLY=0
  _REMAINING=()

  while [[ $# -gt 0 ]]; do
    case "$1" in
      --read-only)        _READ_ONLY=1; shift ;;
      --model)            _MODEL="$2"; shift 2 ;;
      --model=*)          _MODEL="${1#--model=}"; shift ;;
      --base)             _BASE="$2"; shift 2 ;;
      --base=*)           _BASE="${1#--base=}"; shift ;;
      --add-dir)          _ADD_DIRS+=("$2"); shift 2 ;;
      --add-dir=*)        _ADD_DIRS+=("${1#--add-dir=}"); shift ;;
      --resume)           _RESUME="LATEST_MARKER"; shift ;;
      --resume=*)         _RESUME="${1#--resume=}"; shift ;;
      --continue)         _CONTINUE=1; shift ;;
      -n|--name)          _NAME="$2"; shift 2 ;;
      --name=*)           _NAME="${1#--name=}"; shift ;;
      --effort)           _EFFORT="$2"; shift 2 ;;
      --effort=*)         _EFFORT="${1#--effort=}"; shift ;;
      --reasoning-effort) _EFFORT="$2"; shift 2 ;;
      --reasoning-effort=*) _EFFORT="${1#--reasoning-effort=}"; shift ;;
      --allow-tool)       _ALLOW_TOOLS+=("$2"); shift 2 ;;
      --allow-tool=*)     _ALLOW_TOOLS+=("${1#--allow-tool=}"); shift ;;
      --deny-tool)        _DENY_TOOLS+=("$2"); shift 2 ;;
      --deny-tool=*)      _DENY_TOOLS+=("${1#--deny-tool=}"); shift ;;
      --available-tools)  _AVAILABLE_TOOLS+=("$2"); shift 2 ;;
      --available-tools=*) _AVAILABLE_TOOLS+=("${1#--available-tools=}"); shift ;;
      --excluded-tools)   _EXCLUDED_TOOLS+=("$2"); shift 2 ;;
      --excluded-tools=*) _EXCLUDED_TOOLS+=("${1#--excluded-tools=}"); shift ;;
      --share-gist)       _SHARE_GIST=1; shift ;;
      --wait|--background) shift ;;  # exec controls, consumed by slash command
      --)                 shift; while [[ $# -gt 0 ]]; do _REMAINING+=("$1"); shift; done; break ;;
      *)                  _REMAINING+=("$1"); shift ;;
    esac
  done
}

# Append the parsed common flags to a global CMD array, in the order
# Copilot CLI expects them. The caller has already populated CMD with
# the binary, -p "<prompt>", and core flags like --no-ask-user / --share /
# --silent / --allow-all-tools.
copilot_append_common_cmd_flags() {
  local f
  if [[ -n "$_MODEL" ]];   then CMD+=(--model "$_MODEL"); fi
  if [[ -n "$_EFFORT" ]];  then CMD+=(--effort "$_EFFORT"); fi
  if [[ -n "$_NAME" ]];    then CMD+=(--name "$_NAME"); fi
  if [[ "$_RESUME" == "LATEST_MARKER" ]]; then
    CMD+=(--resume)
  elif [[ -n "$_RESUME" ]]; then
    CMD+=(--resume="$_RESUME")
  fi
  if (( _CONTINUE == 1 )); then CMD+=(--continue); fi
  if (( _SHARE_GIST == 1 )); then CMD+=(--share-gist); fi
  for f in "${_ADD_DIRS[@]+"${_ADD_DIRS[@]}"}";        do CMD+=(--add-dir "$f"); done
  for f in "${_ALLOW_TOOLS[@]+"${_ALLOW_TOOLS[@]}"}";  do CMD+=(--allow-tool="$f"); done
  for f in "${_DENY_TOOLS[@]+"${_DENY_TOOLS[@]}"}";    do CMD+=(--deny-tool="$f"); done
  for f in "${_AVAILABLE_TOOLS[@]+"${_AVAILABLE_TOOLS[@]}"}"; do CMD+=(--available-tools="$f"); done
  for f in "${_EXCLUDED_TOOLS[@]+"${_EXCLUDED_TOOLS[@]}"}";   do CMD+=(--excluded-tools="$f"); done
}
