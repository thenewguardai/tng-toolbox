#!/usr/bin/env bash
# ─────────────────────────────────────────────────────────────────
# jobs.sh — async job lifecycle: rescue, status, result, cancel,
# list, cleanup. Sourced by copilot-companion.sh.
# ─────────────────────────────────────────────────────────────────

# Default cleanup horizon — jobs older than this many days are removed
# by `cleanup` when no explicit value is passed.
: "${COPILOT_JOB_RETENTION_DAYS:=14}"

_jobs_root() { copilot_jobs_dir; }

# Most-recent job by mtime, empty if none exist.
_latest_job_id() {
  local jobs_dir
  jobs_dir="$(_jobs_root)"
  if [[ ! -d "$jobs_dir" ]]; then return; fi
  find "$jobs_dir" -mindepth 1 -maxdepth 1 -type d -printf '%T@ %f\n' 2>/dev/null \
    | sort -rn | head -1 | cut -d' ' -f2-
}

_resolve_job_id() {
  local job_id="${1:-}"
  if [[ -z "$job_id" ]]; then
    job_id="$(_latest_job_id)"
  fi
  local jobs_dir
  jobs_dir="$(_jobs_root)"
  if [[ -z "$job_id" || ! -d "$jobs_dir/$job_id" ]]; then
    return 1
  fi
  echo "$job_id"
}

# Status string for a job dir: running | done | failed (N) | unknown.
_status_of() {
  local dir="$1"
  if [[ -f "$dir/exit_code" ]]; then
    local code
    code="$(cat "$dir/exit_code" 2>/dev/null || echo "?")"
    if [[ "$code" == "0" ]]; then echo "done"; else echo "failed ($code)"; fi
    return
  fi
  if [[ -f "$dir/pid" ]]; then
    local pid
    pid="$(cat "$dir/pid")"
    if kill -0 "$pid" 2>/dev/null; then
      echo "running"; return
    fi
  fi
  echo "unknown"
}

# ── Subcommand: rescue ─────────────────────────────────────────
# Dispatches a Copilot job. Default behavior is fire-and-return:
# print the JOB_ID and follow-up commands, leaving the work running
# under setsid. If --wait is passed, run foreground synchronously
# and stream output instead.
cmd_rescue() {
  # --wait/--background determines mode here too (parser strips them
  # silently, so we sniff for them ahead of the parse).
  local mode="dispatch"
  for a in "$@"; do
    case "$a" in
      --wait) mode="wait" ;;
      --background) mode="dispatch" ;;
    esac
  done

  copilot_parse_common_flags "$@"
  local task="${_REMAINING[*]+"${_REMAINING[*]}"}"

  if [[ -z "$task" ]]; then
    echo "ERROR: /copilot:rescue needs a task description." >&2
    return 2
  fi

  local copilot_bin
  copilot_bin="$(copilot_find_bin)"
  if [[ -z "$copilot_bin" ]]; then
    copilot_print_install_help >&2
    return 1
  fi

  if [[ "$mode" == "wait" ]]; then
    # Foreground synchronous run — stream output, no JOB_ID needed.
    # shellcheck disable=SC2206
    CMD=($copilot_bin -p "$task" --no-ask-user)
    if (( _READ_ONLY == 0 )); then CMD+=(--allow-all-tools); fi
    copilot_append_common_cmd_flags

    set +e
    "${CMD[@]}"
    local rc=$?
    set -e
    return "$rc"
  fi

  # Background dispatch — setsid daemon, JOB_ID returned.
  local jobs_dir job_id job_dir share_path timestamp
  jobs_dir="$(_jobs_root)"
  mkdir -p "$jobs_dir"
  timestamp="$(date -u +'%Y%m%dT%H%M%SZ')"
  job_id="copilot-${timestamp}-$$"
  job_dir="$jobs_dir/$job_id"
  if [[ -d "$job_dir" ]]; then
    echo "ERROR: job dir already exists: $job_dir" >&2
    return 1
  fi
  mkdir -p "$job_dir"
  share_path="$job_dir/share.md"

  # shellcheck disable=SC2206
  CMD=($copilot_bin -p "$task" --no-ask-user)
  # Backgrounded jobs need --share unless the user explicitly asked
  # for --share-gist instead (otherwise /copilot:result has no transcript).
  if (( _SHARE_GIST == 0 )); then
    CMD+=(--share "$share_path")
  fi
  if (( _READ_ONLY == 0 )); then CMD+=(--allow-all-tools); fi
  copilot_append_common_cmd_flags

  {
    printf 'job_id=%s\n' "$job_id"
    printf 'started_at=%s\n' "$timestamp"
    printf 'model=%s\n' "${_MODEL:-default}"
    printf 'effort=%s\n' "${_EFFORT:-default}"
    printf 'name=%s\n' "${_NAME:-}"
    printf 'resume=%s\n' "${_RESUME:-}"
    printf 'continue=%s\n' "$_CONTINUE"
    printf 'read_only=%s\n' "$_READ_ONLY"
    printf 'share_path=%s\n' "$share_path"
    printf 'task=%s\n' "${task//$'\n'/ }"
  } > "$job_dir/meta"

  : > "$job_dir/log"

  local script_dir
  script_dir="$(copilot_plugin_root)/scripts"
  setsid nohup bash "$script_dir/_run-job.sh" "$job_dir" "${CMD[@]}" \
    </dev/null >/dev/null 2>&1 &
  local job_pid=$!
  echo "$job_pid" > "$job_dir/pid"
  disown "$job_pid" 2>/dev/null || true

  cat <<REPORT
JOB_ID=$job_id
PID=$job_pid
LOG=$job_dir/log
SHARE=$share_path

Track with:   /copilot:status $job_id
View result:  /copilot:result $job_id
Cancel:       /copilot:cancel $job_id
REPORT
}

# ── Subcommand: status ─────────────────────────────────────────
cmd_status() {
  local job_id
  if ! job_id="$(_resolve_job_id "${1:-}")"; then
    echo "No matching job." >&2
    return 1
  fi
  local dir
  dir="$(_jobs_root)/$job_id"
  echo "JOB_ID=$job_id"
  echo "STATUS=$(_status_of "$dir")"
  if [[ -f "$dir/meta" ]]; then cat "$dir/meta"; fi
  if [[ -f "$dir/log" ]]; then
    echo "log_bytes=$(wc -c < "$dir/log")"
    echo "log_lines=$(wc -l < "$dir/log")"
  fi
}

# ── Subcommand: result ─────────────────────────────────────────
cmd_result() {
  local job_id
  if ! job_id="$(_resolve_job_id "${1:-}")"; then
    echo "No matching job." >&2
    return 1
  fi
  local dir status
  dir="$(_jobs_root)/$job_id"
  status="$(_status_of "$dir")"

  echo "── Job: $job_id [$status] ──"
  if [[ -s "$dir/share.md" ]]; then
    cat "$dir/share.md"
  elif [[ -s "$dir/log" ]]; then
    echo "(no share transcript yet — showing raw log)"
    echo
    cat "$dir/log"
  else
    echo "(no output yet)"
  fi
}

# ── Subcommand: cancel ─────────────────────────────────────────
cmd_cancel() {
  local job_id
  if ! job_id="$(_resolve_job_id "${1:-}")"; then
    echo "No matching job." >&2
    return 1
  fi
  local dir
  dir="$(_jobs_root)/$job_id"

  if [[ -f "$dir/exit_code" ]]; then
    echo "$job_id already finished (exit $(cat "$dir/exit_code"))."
    return 0
  fi
  if [[ ! -f "$dir/pid" ]]; then
    echo "$job_id: no pid file." >&2
    return 1
  fi

  local pid
  pid="$(cat "$dir/pid")"
  if ! kill -0 "$pid" 2>/dev/null; then
    echo "$job_id: process $pid not running."
    return 0
  fi

  if kill -TERM -- "-$pid" 2>/dev/null; then sleep 1; fi
  if kill -0 "$pid" 2>/dev/null; then
    kill -KILL -- "-$pid" 2>/dev/null || true
  fi

  if [[ ! -f "$dir/exit_code" ]]; then
    echo "130" > "$dir/exit_code"
  fi
  echo "$job_id: cancelled."
}

# ── Subcommand: list ───────────────────────────────────────────
cmd_list() {
  local jobs_dir
  jobs_dir="$(_jobs_root)"
  if [[ ! -d "$jobs_dir" ]] || [[ -z "$(ls -A "$jobs_dir" 2>/dev/null)" ]]; then
    echo "No copilot jobs."
    return
  fi
  printf '%-40s %-12s %s\n' "JOB_ID" "STATUS" "TASK"
  while IFS= read -r dir; do
    local id status task
    id="$(basename "$dir")"
    status="$(_status_of "$dir")"
    task="$(grep -m1 -E '^(task|prompt)=' "$dir/meta" 2>/dev/null | cut -d= -f2- | cut -c1-60)"
    printf '%-40s %-12s %s\n' "$id" "$status" "$task"
  done < <(find "$jobs_dir" -mindepth 1 -maxdepth 1 -type d -printf '%T@ %p\n' \
              | sort -rn | cut -d' ' -f2-)
}

# ── Subcommand: cleanup ────────────────────────────────────────
# Removes finished job directories older than --days N (default
# COPILOT_JOB_RETENTION_DAYS, 14). Skips running jobs.
cmd_cleanup() {
  local days="$COPILOT_JOB_RETENTION_DAYS"
  while [[ $# -gt 0 ]]; do
    case "$1" in
      --days) days="$2"; shift 2 ;;
      *) shift ;;
    esac
  done

  local jobs_dir
  jobs_dir="$(_jobs_root)"
  if [[ ! -d "$jobs_dir" ]]; then
    echo "Nothing to clean."
    return 0
  fi

  local removed=0 skipped=0
  while IFS= read -r dir; do
    local status
    status="$(_status_of "$dir")"
    if [[ "$status" == "running" ]]; then
      skipped=$((skipped + 1))
      continue
    fi
    rm -rf "$dir"
    removed=$((removed + 1))
  done < <(find "$jobs_dir" -mindepth 1 -maxdepth 1 -type d -mtime "+$days" 2>/dev/null)

  echo "cleanup: removed $removed, skipped $skipped (running)"
}
