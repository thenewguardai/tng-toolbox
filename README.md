# tng-toolbox

Developer tools and workflow extensions for Claude Code, from [The New Guard](https://thenewguard.ai).

```bash
# Register the marketplace (one-time)
/plugin marketplace add thenewguardai/tng-toolbox

# Install what you need
/plugin install chronicle@tng-toolbox
```

## Plugins

| Plugin | What it does | Status |
|---|---|---|
| [chronicle](./chronicle) | Attach AI conversations to git commits as notes — automatic provenance for every commit | ✅ v0.2.0 |
| [copilot-plugin-cc](./copilot-plugin-cc) | Delegate work to GitHub Copilot CLI — review, adversarial-review, plan, rescue with `--wait`/`--background`, session continuity, `--effort`, fine-grained tool permissions, subagent forwarder, opt-in Stop review gate | ✅ v0.3.0 |

## What is This?

tng-toolbox is a Claude Code [plugin marketplace](https://code.claude.com/docs/en/plugins) — a collection of independent plugins you install individually. Each plugin is self-contained with its own hooks, skills, commands, and scripts.

The collection focuses on **developer workflow**: git provenance, code review, testing, and the glue between AI coding sessions and your existing tools.

## Install a Plugin

You can install from the marketplace (recommended):

```
/plugin marketplace add thenewguardai/tng-toolbox
/plugin install chronicle@tng-toolbox
```

Or install a single plugin directly by URL:

```
/plugin install https://github.com/thenewguardai/tng-toolbox/tree/main/chronicle
```

Or clone and install locally:

```bash
git clone https://github.com/thenewguardai/tng-toolbox.git
claude --plugin-dir ./tng-toolbox/chronicle
```

## Contributing

See [CONTRIBUTING.md](./CONTRIBUTING.md).

## License

MIT

---

Built by [The New Guard AI](https://thenewguard.ai) · [Newsletter](https://thenewguard.ai) · [GitHub](https://github.com/thenewguardai)
