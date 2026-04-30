#!/usr/bin/env bash
# ─────────────────────────────────────────────────────────────────
# run.sh — synchronous Copilot invocations (review, plan, etc.).
# Sourced by copilot-companion.sh.
# ─────────────────────────────────────────────────────────────────

# ── Subcommand: review ─────────────────────────────────────────
# Stock code review of the current branch's changes. Always read-only.
cmd_review() {
  copilot_parse_common_flags "$@"
  local base="${_BASE:-main}"
  local focus="${_REMAINING[*]+"${_REMAINING[*]}"}"

  local prompt
  prompt="$(copilot_load_prompt review "BASE=$base" "FOCUS=${focus:-(none provided)}")"

  local copilot_bin
  copilot_bin="$(copilot_find_bin)"
  if [[ -z "$copilot_bin" ]]; then
    copilot_print_install_help >&2
    return 1
  fi

  # Read-only: no --allow-all-tools. -s strips usage/decoration; review
  # output is meant to be relayed verbatim.
  # shellcheck disable=SC2206
  CMD=($copilot_bin -p "$prompt" --no-ask-user -s)
  copilot_append_common_cmd_flags

  set +e
  "${CMD[@]}"
  local rc=$?
  set -e
  return "$rc"
}

# ── Subcommand: adversarial-review ─────────────────────────────
cmd_adversarial_review() {
  copilot_parse_common_flags "$@"
  local base="${_BASE:-main}"
  local focus="${_REMAINING[*]+"${_REMAINING[*]}"}"

  local prompt
  prompt="$(copilot_load_prompt adversarial-review "BASE=$base" "FOCUS=${focus:-(none provided)}")"

  local copilot_bin
  copilot_bin="$(copilot_find_bin)"
  if [[ -z "$copilot_bin" ]]; then
    copilot_print_install_help >&2
    return 1
  fi

  # shellcheck disable=SC2206
  CMD=($copilot_bin -p "$prompt" --no-ask-user -s)
  copilot_append_common_cmd_flags

  set +e
  "${CMD[@]}"
  local rc=$?
  set -e
  return "$rc"
}

# ── Subcommand: plan ───────────────────────────────────────────
cmd_plan() {
  copilot_parse_common_flags "$@"
  local request="${_REMAINING[*]+"${_REMAINING[*]}"}"
  if [[ -z "$request" ]]; then
    echo "ERROR: /copilot:plan needs a description of what to plan." >&2
    return 2
  fi

  local prompt
  prompt="$(copilot_load_prompt plan "REQUEST=$request")"

  local copilot_bin
  copilot_bin="$(copilot_find_bin)"
  if [[ -z "$copilot_bin" ]]; then
    copilot_print_install_help >&2
    return 1
  fi

  # shellcheck disable=SC2206
  CMD=($copilot_bin -p "$prompt" --no-ask-user -s)
  copilot_append_common_cmd_flags

  set +e
  "${CMD[@]}"
  local rc=$?
  set -e
  return "$rc"
}
