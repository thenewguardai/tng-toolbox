# tng-toolbox

Developer tools and workflow extensions for Claude Code, from [The New Guard](https://thenewguard.ai).

```bash
# Register the marketplace (one-time)
/plugin marketplace add thenewguardai/tng-toolbox

# Install what you need
/plugin install chronicle@tng-toolbox
```

## Plugins

| Plugin | Install | What it does | Source |
|---|---|---|---|
| **chronicle** | `/plugin install chronicle@tng-toolbox` | Attach AI conversations to git commits as notes — automatic provenance for every commit | [./chronicle](./chronicle) · v0.2.0 |
| **pii-guard** | `/plugin install pii-guard@tng-toolbox` | Refuse tool calls that would send your email, phone, address or name to an outside service: curl User-Agents, query strings, inline and written scripts, web fetches, searches, MCP calls | [./pii-guard](./pii-guard) · v0.1.0 |
| **session-recall** | `/plugin install session-recall@tng-toolbox` | Find what was said, decided or run in past Claude Code and Codex sessions: a local full-text index over the transcripts on disk, and a skill that searches it | [./session-recall](./session-recall) · v0.1.0 |
| **copilot** | `/plugin install copilot@tng-toolbox` | Delegate work to GitHub Copilot CLI — review, adversarial-review, plan, rescue with `--wait`/`--background`, session continuity, `--effort`, fine-grained tool permissions, subagent forwarder, opt-in Stop review gate | [./copilot-plugin-cc](./copilot-plugin-cc) · v0.3.0 |

> **Note:** Plugin names (used in `/plugin install` and slash command prefixes like `/copilot:*`) may differ from their source directory names. Install with the **Install** column command — not the directory name.

## What is This?

tng-toolbox is a Claude Code [plugin marketplace](https://code.claude.com/docs/en/plugins) — a collection of independent plugins you install individually. Each plugin is self-contained with its own hooks, skills, commands, and scripts.

The collection focuses on **developer workflow**: git provenance, code review, testing, and the glue between AI coding sessions and your existing tools.

## Install a Plugin

Install from the marketplace (recommended):

```
/plugin marketplace add thenewguardai/tng-toolbox
/plugin install chronicle@tng-toolbox
/plugin install copilot@tng-toolbox
/plugin install pii-guard@tng-toolbox
/plugin install session-recall@tng-toolbox
```

Or install a single plugin directly by URL:

```
/plugin install https://github.com/thenewguardai/tng-toolbox/tree/main/chronicle
/plugin install https://github.com/thenewguardai/tng-toolbox/tree/main/copilot-plugin-cc
/plugin install https://github.com/thenewguardai/tng-toolbox/tree/main/pii-guard
/plugin install https://github.com/thenewguardai/tng-toolbox/tree/main/session-recall
```

Or clone and install locally:

```bash
git clone https://github.com/thenewguardai/tng-toolbox.git
claude --plugin-dir ./tng-toolbox/chronicle
claude --plugin-dir ./tng-toolbox/copilot-plugin-cc
claude --plugin-dir ./tng-toolbox/pii-guard
claude --plugin-dir ./tng-toolbox/session-recall
```

## Contributing

See [CONTRIBUTING.md](./CONTRIBUTING.md).

## License

MIT

---

Built by [The New Guard AI](https://thenewguard.ai) · [Newsletter](https://thenewguard.ai) · [GitHub](https://github.com/thenewguardai)
