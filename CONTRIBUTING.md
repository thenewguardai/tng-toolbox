# Contributing to tng-toolbox

## Adding a New Plugin

1. **Create your plugin directory** at the repo root:

   ```
   my-plugin/
   ├── .claude-plugin/
   │   └── plugin.json
   ├── README.md
   └── (hooks, skills, commands, agents, scripts as needed)
   ```

2. **Write your `plugin.json`** with at minimum:

   ```json
   {
     "name": "my-plugin",
     "description": "What it does in one sentence",
     "version": "0.1.0",
     "author": { "name": "Your Name" }
   }
   ```

3. **Register it** in `.claude-plugin/marketplace.json` by adding an entry to the `plugins` array.

4. **Write a README** in your plugin directory. This is shown on marketplace detail pages.

5. **Open a PR** with your changes.

## Plugin Guidelines

- **One plugin, one concern.** Don't bundle unrelated functionality.
- **Scripts over inline commands.** Put logic in `scripts/`, not in JSON strings.
- **Use `${CLAUDE_PLUGIN_ROOT}`** for all file paths in hooks.
- **Test locally** with `claude --plugin-dir ./your-plugin` before submitting.
- **Document everything.** Your README should cover install, usage, configuration, and any requirements.

## Versioning

Each plugin tracks its own version in `plugin.json`. Bump it when you make changes:
- Patch (0.1.x): Bug fixes, minor tweaks
- Minor (0.x.0): New features, new commands
- Major (x.0.0): Breaking changes to config or behavior

## Code Style

- Shell scripts: `set -euo pipefail`, shellcheck-clean
- Python: 3.8+ compatible, no external dependencies unless absolutely necessary
- JSON: 2-space indent, trailing newline
