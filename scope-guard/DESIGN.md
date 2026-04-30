# scope-guard — Design Document

**Status:** Approved for implementation
**Version:** 0.1.0
**Plugin type:** Hooks (UserPromptSubmit + PreToolUse)

## Purpose

Detect and prevent scope creep during Claude Code sessions. When Claude starts editing files outside the boundaries of the original task, scope-guard warns and optionally blocks the action.

## Architecture

```
scope-guard/
├── .claude-plugin/
│   └── plugin.json
├── hooks/
│   └── hooks.json
├── scripts/
│   ├── capture-scope.sh        # UserPromptSubmit → saves initial goal + scope
│   ├── check-file-scope.sh     # PreToolUse Write|Edit|MultiEdit → checks paths
│   └── check-bash-scope.sh     # PreToolUse Bash → catches file-write bypasses
├── commands/
│   ├── scope-status.md         # /scope-guard:status
│   └── scope-expand.md         # /scope-guard:expand <path>
├── skills/
│   └── scope-guard-setup/
│       └── SKILL.md
├── tests/
│   ├── test_check_scope.py
│   └── test_scope_guard.bash
└── README.md
```

## Hook Configuration

```json
{
  "UserPromptSubmit": [
    {
      "hooks": [
        {
          "type": "command",
          "command": "bash ${CLAUDE_PLUGIN_ROOT}/scripts/capture-scope.sh"
        }
      ]
    }
  ],
  "PreToolUse": [
    {
      "matcher": "Write|Edit|MultiEdit",
      "hooks": [
        {
          "type": "command",
          "command": "bash ${CLAUDE_PLUGIN_ROOT}/scripts/check-file-scope.sh"
        }
      ]
    },
    {
      "matcher": "Bash",
      "hooks": [
        {
          "type": "command",
          "command": "bash ${CLAUDE_PLUGIN_ROOT}/scripts/check-bash-scope.sh"
        }
      ]
    }
  ]
}
```

## Hook Flow

```
┌─────────────────────────────┐
│  Session starts             │
│  User types first prompt    │
└──────────┬──────────────────┘
           │
           ▼
┌─────────────────────────────┐
│  UserPromptSubmit           │
│  capture-scope.sh           │
│                             │
│  1. Read .scope-guardrc     │
│     (explicit paths/globs)  │
│  2. git diff --name-only    │
│     → derive parent dirs    │
│  3. Regex-extract paths     │
│     from prompt text        │
│  4. Union all sources       │
│  5. Write state file:       │
│     $PLUGIN_DATA/sessions/  │
│     ${SESSION_ID}.json      │
└──────────┬──────────────────┘
           │
           ▼
┌─────────────────────────────┐
│  Claude works normally...   │
│  Reads, searches, reasons   │
│  (not gated)                │
└──────────┬──────────────────┘
           │
           ▼
┌─────────────────────────────────────────────────┐
│  Claude calls Write/Edit          │ Bash        │
│  check-file-scope.sh              │ check-bash  │
│                                   │ -scope.sh   │
│  • Read state file                │             │
│  • Compare file_path vs scope     │ • Parse cmd │
│  • In scope → exit 0 (allow)     │   for sed,  │
│  • Out of scope:                  │   awk, tee, │
│    warn mode → first time: allow  │   python,   │
│      + additionalContext warning  │   echo >,   │
│    warn mode → repeat: deny       │   cat >     │
│    strict mode → deny             │ • Extract   │
│    log mode → allow + log         │   target    │
│                                   │   paths     │
│                                   │ • Same      │
│                                   │   scope     │
│                                   │   check     │
└───────────────────────────────────┴─────────────┘
```

## Scope Resolution

Three sources, evaluated in order and unioned:

### 1. Explicit config (`.scope-guardrc`)

```ini
# Directories and files Claude may modify
SCOPE_PATHS=src/auth,src/middleware,tests/auth

# Glob patterns (optional, complements SCOPE_PATHS)
SCOPE_GLOBS=src/auth/**,tests/**/*.test.ts

# Strictness: warn (default), strict, log
SCOPE_MODE=warn
```

### 2. Git working state

```bash
git diff --name-only HEAD         # Modified tracked files
git diff --cached --name-only     # Staged files
```

Parent directories are derived: if `src/auth/tokens.ts` is modified, `src/auth/` is added to scope.

### 3. Paths in the initial prompt

Regex extraction of file paths and directory references from the user's first message:
- Absolute paths: `/src/auth/tokens.ts`
- Relative paths: `src/auth/tokens.ts`
- Directory references: `the auth module`, `src/auth/`

Only explicit path-like strings are extracted (no fuzzy matching — that would require an LLM call).

### Scope expansion at runtime

The `/scope-guard:expand <path>` command adds paths to the session state, widening the scope without restarting. Implicit expansion also happens: when Claude writes to a file and it's allowed (either in-scope or first-warning in warn mode), that file's parent directory is added to scope.

## State File

Stored at `${CLAUDE_PLUGIN_DATA}/sessions/${SESSION_ID}.json`:

```json
{
  "session_id": "abc123",
  "created_at": "2026-03-29T17:00:00Z",
  "initial_prompt": "Fix the auth token refresh bug",
  "mode": "warn",
  "scope": {
    "explicit": ["src/auth/", "tests/auth/"],
    "git_derived": ["src/auth/", "chronicle/scripts/"],
    "prompt_derived": ["src/auth/tokens.ts"],
    "expanded": []
  },
  "violations": [
    {
      "path": "src/middleware/cors.ts",
      "tool": "Edit",
      "action": "warned",
      "timestamp": "2026-03-29T17:05:00Z"
    }
  ]
}
```

## Scope Check Logic

```
is_in_scope(file_path):
  all_paths = union(explicit, git_derived, prompt_derived, expanded)

  # Direct match
  if file_path starts with any path in all_paths → IN SCOPE

  # Glob match
  if file_path matches any glob in SCOPE_GLOBS → IN SCOPE

  # Common ancillary files are always in scope
  if file_path is a root config file (package.json, tsconfig.json,
     .gitignore, Makefile, etc.) → IN SCOPE

  # Otherwise → OUT OF SCOPE
```

### Always-allowed files

Certain root-level files are always in scope because almost every task touches them:
- `package.json`, `package-lock.json`, `yarn.lock`, `pnpm-lock.yaml`
- `tsconfig.json`, `tsconfig.*.json`
- `.gitignore`, `.eslintrc*`, `.prettierrc*`
- `Makefile`, `Dockerfile`, `docker-compose.yml`
- `Cargo.toml`, `Cargo.lock`, `go.mod`, `go.sum`, `pyproject.toml`, `requirements.txt`

These are configurable via `SCOPE_ALLOW_ALWAYS` in `.scope-guardrc`.

## Strictness Modes

### `warn` (default)

First out-of-scope write to a given directory:
- **Allow** the action
- Return `additionalContext`: "scope-guard: this file is outside your current task scope (src/auth/). If this edit is necessary, continue — but stay focused on the original task."
- Log the warning in state file
- Add the file's parent directory to `expanded` so subsequent writes there pass

Second out-of-scope write to a *new* directory (after already being warned about another area):
- **Deny** with reason: "scope-guard: multiple areas outside original scope. Use /scope-guard:expand <path> to widen scope, or refocus on the original task."

### `strict`

Every out-of-scope write:
- **Deny** immediately with reason and suggestion to use `/scope-guard:expand`

### `log`

Never block. Log all out-of-scope writes to state file. Review with `/scope-guard:status`.

## Bash Bypass Prevention

Claude is documented (issue #29709) to circumvent Write/Edit blocks by using Bash with `sed -i`, `awk`, `python -c`, `echo >`, `cat >`, `tee`, etc.

`check-bash-scope.sh` parses the command for file-modifying patterns:

```bash
# Patterns that indicate file modification
sed -i              → extract target file
awk -i inplace      → extract target file
perl -pi -e         → extract target file
python -c "open(*).write"  → extract file path from open()
python3 -c "..."    → same
echo ... > file     → extract redirect target
echo ... >> file    → extract redirect target
cat ... > file      → extract redirect target
tee file            → extract target
mv ... target       → extract target
cp ... target       → extract target
```

For each extracted path, apply the same scope check. Non-file-modifying Bash commands pass through ungated.

## Output Format

### Deny response (JSON on stdout, exit 0)

```json
{
  "hookSpecificOutput": {
    "hookEventName": "PreToolUse",
    "permissionDecision": "deny",
    "permissionDecisionReason": "scope-guard: src/unrelated/file.ts is outside the current task scope [src/auth/]. Use /scope-guard:expand src/unrelated/ to widen scope."
  }
}
```

### Soft warning response (JSON on stdout, exit 0)

```json
{
  "hookSpecificOutput": {
    "hookEventName": "PreToolUse",
    "additionalContext": "scope-guard: src/middleware/cors.ts is outside the original task scope [src/auth/]. This edit was allowed, but stay focused on the original task. Further drift will be blocked."
  }
}
```

## Commands

### `/scope-guard:status`

Shows current scope boundaries, violations, and mode:

```
Scope Guard — session abc123

Mode: warn
Scope:
  src/auth/           (explicit)
  tests/auth/         (git diff)
  src/middleware/      (expanded after warning)

Violations: 1
  src/middleware/cors.ts — warned, then expanded (17:05)

Out-of-scope writes will be warned then blocked.
Use /scope-guard:expand <path> to widen scope.
```

### `/scope-guard:expand <path>`

Adds a path to the session scope:

```
Scope expanded: src/utils/ added to allowed paths.
```

## Edge Cases

- **First commit in repo**: `git diff --name-only HEAD` fails. Fall back to staged files only.
- **No .scope-guardrc and no git diff**: scope is derived entirely from prompt paths. If none found, scope-guard operates in log mode (warns but never blocks).
- **Monorepos**: scope naturally restricts to the relevant package directories.
- **New file creation (Write)**: the file doesn't exist yet, but its parent directory is checked against scope.
- **Bash commands with pipes**: extract the *last* file target in a pipeline.

## Dependencies

- `jq` (JSON parsing in hooks)
- Bash 4+ (associative arrays for violation tracking)
- Git (for diff-based scope inference)

## Security Considerations

- State files stored in `${CLAUDE_PLUGIN_DATA}` (per-plugin persistent storage, not in the repo)
- `.scope-guardrc` is an INI-style config sourced by bash — only simple KEY=value assignments; no command execution
- Scope check is path-prefix based, not symlink-resolved. A symlink could bypass the check. This is acceptable for the threat model (preventing accidental drift, not adversarial bypass).
