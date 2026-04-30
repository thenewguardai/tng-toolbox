---
description: Verify GitHub Copilot CLI is installed and authenticated for use with this plugin
disable-model-invocation: true
allowed-tools: Bash(bash:*)
---

Run the copilot install/auth check and surface the result to the user:

```bash
bash "${CLAUDE_PLUGIN_ROOT}/scripts/copilot-companion.sh" setup
```

The script prints a pass/fail report. If any check failed:

- If the binary is missing, suggest the appropriate install command for the user's OS (npm, brew, or direct download). Don't run the install — they should do it themselves.
- If a GitHub token isn't set, walk through the env-var precedence: `COPILOT_GITHUB_TOKEN` > `GH_TOKEN` > `GITHUB_TOKEN`. If they have `gh` installed and authenticated, `gh auth token` can be assigned to one of these.
- If Node is too old, point at the version requirement (>= 22).

Don't paraphrase the script's output — show it as-is, then add follow-up suggestions if needed.
