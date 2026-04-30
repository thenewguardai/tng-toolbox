#!/usr/bin/env bash
# ─────────────────────────────────────────────────────────────────
# check.sh — install/auth verification logic.
# Sourced by copilot-companion.sh as the `setup` subcommand.
# ─────────────────────────────────────────────────────────────────

cmd_setup() {
  local pass=0 fail=0

  ok()   { echo "  ✓ $*"; pass=$((pass + 1)); }
  miss() { echo "  ✗ $*"; fail=$((fail + 1)); }
  warn() { echo "  ! $*"; }

  echo "── copilot setup check ───────────────────────────────────────"

  local copilot_bin
  copilot_bin="$(copilot_find_bin)"
  if [[ -n "$copilot_bin" ]]; then
    ok "copilot binary: $copilot_bin"
  else
    miss "copilot binary not found on PATH"
    echo
    copilot_print_install_help
  fi

  if command -v node >/dev/null 2>&1; then
    local node_version node_major
    node_version="$(node --version 2>/dev/null | sed 's/^v//')"
    node_major="${node_version%%.*}"
    if [[ "$node_major" =~ ^[0-9]+$ ]] && (( node_major >= 22 )); then
      ok "Node.js $node_version (>= 22)"
    else
      miss "Node.js $node_version (need >= 22)"
    fi
  else
    warn "node not on PATH — only relevant if you installed via npm"
  fi

  if copilot_has_auth; then
    local var
    for var in COPILOT_GITHUB_TOKEN GH_TOKEN GITHUB_TOKEN; do
      if [[ -n "${!var:-}" ]]; then
        ok "auth: \$$var is set"
        break
      fi
    done
  else
    miss "no GitHub token in environment"
    cat <<'AUTH'

  Set one of the following (in priority order):
    export COPILOT_GITHUB_TOKEN=ghp_...
    export GH_TOKEN=ghp_...
    export GITHUB_TOKEN=ghp_...

  Or use `gh auth login` if you have the GitHub CLI installed; gh exposes
  the token via GH_TOKEN automatically for child processes.
AUTH
  fi

  local tool
  for tool in jq date find; do
    if command -v "$tool" >/dev/null 2>&1; then
      ok "$tool available"
    else
      miss "$tool not on PATH (used by plugin scripts)"
    fi
  done

  if (( fail == 0 )) && [[ -n "$copilot_bin" ]]; then
    if "$copilot_bin" --version >/dev/null 2>&1; then
      local version
      version="$("$copilot_bin" --version 2>/dev/null | head -1)"
      ok "copilot --version: $version"
    else
      warn "copilot --version did not respond cleanly (may still work)"
    fi
  fi

  echo
  echo "── result: $pass pass / $fail fail ──────────────────────────"

  if (( fail > 0 )); then
    return 1
  fi
  return 0
}
