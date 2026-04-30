---
name: copilot-result-handling
description: Internal guidance for presenting Copilot helper output back to the user
user-invocable: false
---

# Copilot Result Handling

When the helper returns Copilot output:

- Preserve the helper's verdict, summary, findings, and next-steps structure exactly. Do not reorder or merge sections.
- For review output, present findings ordered by severity (most severe first).
- Use the file paths and line numbers exactly as the helper reports them.
- Preserve evidence boundaries. If Copilot marked something as an inference, an open question, or "uncertain", keep that distinction in your reply.
- Preserve output sections when the prompt asked for them (observed facts, inferences, open questions, touched files, next steps).
- If there are no findings, say that explicitly and keep any residual-risk note brief. Don't pad to look thorough.
- If Copilot made edits during a `rescue` run, say so explicitly and list the touched files when the helper provides them.
- For `copilot:copilot-rescue`, do not turn a failed or incomplete Copilot run into a Claude-side implementation attempt. Report the failure and stop.
- For `copilot:copilot-rescue`, if Copilot was never successfully invoked, do not generate a substitute answer at all.

**CRITICAL**: After presenting `/copilot:review` or `/copilot:adversarial-review` findings, **STOP**. Do not make any code changes. Do not fix any issues. You **MUST** explicitly ask the user which issues, if any, they want fixed before touching a single file. Auto-applying fixes from a review is strictly forbidden, even if the fix is obvious.

Failure modes:

- If the helper reports malformed output or a failed Copilot run, include the most actionable stderr lines and stop there instead of guessing.
- If the helper reports that setup or authentication is required, direct the user to `/copilot:setup` and do not improvise alternate auth flows.
- If a backgrounded job is still `running` when the user calls `/copilot:result`, say so plainly and remind them they can `/copilot:cancel` if it's stuck.
