---
name: copilot-delegate
description: >
  Routes natural-language delegation requests to GitHub Copilot CLI. Use when
  the user says things like "ask Copilot to ...", "have Copilot ...", "let
  Copilot handle ...", "send this to Copilot", or otherwise indicates they
  want a task handed off to Copilot rather than worked on directly.
---

# Delegating to Copilot

When the user wants something handed to Copilot CLI rather than worked on directly, route the request through the `/copilot:rescue` slash command. Don't invent your own wrapper or call the binary yourself — `/copilot:rescue` already handles the background dispatch, job ID, and follow-up commands.

## Trigger phrases

Activate when the user says things like:

- "Ask Copilot to ..."
- "Have Copilot ..."
- "Get Copilot to ..."
- "Send this to Copilot ..."
- "Let Copilot handle ..."
- "Delegate <X> to Copilot"

Phrases like "what do you think Copilot would say" or "how does Copilot do this" are *not* delegation — answer those yourself.

## How to delegate

Translate the user's request into a clear, self-contained task description and invoke the slash command:

```
/copilot:rescue <task description>
```

If the request is consultative (review, analyze, explain, plan) rather than mutative, add `--read-only` so Copilot won't modify files:

```
/copilot:rescue --read-only review the auth module for security issues
```

If the user mentioned a specific model, pass it through:

```
/copilot:rescue --model gpt-5.2 implement the rate-limiter
```

If the user wants a specific reasoning level (cost/quality knob), pass `--effort`:

```
/copilot:rescue --effort high redesign the queue scheduler
```

If the user clearly wants the result inline rather than as a backgrounded job, add `--wait`:

```
/copilot:rescue --wait fix the small typo in the README
```

If the user wants to continue prior Copilot work in this directory:

```
/copilot:rescue --continue keep going on the auth refactor
/copilot:rescue --resume=auth-refactor pick up the named session
```

If the user wants to constrain Copilot's tool access:

```
/copilot:rescue --allow-tool='shell(git:*)' --deny-tool='shell(git push)' rebase onto main
```

## After dispatch

`/copilot:rescue` (without `--wait`) returns a JOB_ID and exits. The job runs in the background. Tell the user:

1. The JOB_ID
2. That it's running asynchronously
3. The follow-up commands: `/copilot:status`, `/copilot:result`, `/copilot:cancel`

**Don't** immediately poll for the result — the job has just started. Let the user decide when to check.

`/copilot:rescue --wait` runs synchronously and streams output back; no JOB_ID is involved.

## When *not* to delegate

- The user is asking *you* (Claude) directly. "Fix the tests" without "ask Copilot to" means they want you to fix them.
- The task is trivial and you can do it faster locally.
- Copilot CLI isn't installed (the user will see a setup error from `/copilot:rescue` — point them at `/copilot:setup`).
