# pii-guard

A `PreToolUse` hook that refuses tool calls that would send your personal
details to an outside service: an email in a curl User-Agent, a `mailto=`
query parameter, a phone number in a form post, your name in a search query.

Claude Code puts your account email into every session's context, next to an
instruction never to send it anywhere. That instruction does not hold. An
audit of one developer's 2,384 sessions found the address in 75 commands sent
to outside hosts: 60 times in a User-Agent (SEC EDGAR asks automated clients
for a contact, and sessions then reused the header on news sites, APIs and
anthropic.com), 15 times as a query parameter. A second business address and
the full name went to SEC EDGAR the same way. A rule in a prompt is advice; a
hook is a check that runs every time.

Stdlib Python 3.8+, no dependencies, about 40 ms per checked call. `python3`
must be on your `PATH`: without it the guard cannot run, and it then
[refuses every call it would check](#when-the-guard-itself-fails).

## Install

```bash
/plugin marketplace add thenewguardai/tng-toolbox
/plugin install pii-guard@tng-toolbox
```

It works with no configuration: your Claude account email and your
`git config user.email` are protected from the first call. Run the check
script to see what it loaded (values are masked):

```bash
python3 "$(ls -d ~/.claude/plugins/cache/tng-toolbox/pii-guard/*/ | tail -1)scripts/pii-guard.py" --check
```

## Configure

Optional, at `~/.config/pii-guard/config.json` (or wherever
`PII_GUARD_CONFIG` points; `$XDG_CONFIG_HOME` is honoured). Keep it private:
`chmod 600`. It holds the very details it protects, so it never belongs in a
repository.

```json
{
  "contact": "hello@yourbrand.example",
  "values": [
    "Jane Q. Doe",
    { "label": "phone number", "value": "(555) 010-4477" },
    { "label": "home address", "value": "12 Elm Street" }
  ],
  "patterns": [
    { "label": "email", "pattern": "jane\\.doe(\\+[a-z0-9._-]+)?@example\\.net" },
    { "label": "full name", "pattern": "\\bJane(?: Q\\.?)? Doe\\b" }
  ],
  "safe_hosts": ["*.lab.example.com", "yourbrand.example", "*.yourbrand.example"],
  "allow_tools": ["mcp__claude_ai_Gmail__search_threads", "mcp__claude_ai_Gmail__get_*"],
  "allow_paths": ["~/src/pii-guard/*"],
  "auto_detect": true
}
```

| Key | Meaning |
|---|---|
| `contact` | The address a denial tells the session to use when a site insists on a contact for automated clients (SEC EDGAR's User-Agent, Crossref's `mailto`), with no name. Leave it out and denials say to send no contact and ask you. Without one, sessions tend to invent an address. |
| `values` | Exact text to protect. Case and runs of whitespace are ignored; a value that is mostly digits is treated as a phone number and matched on its last ten digits with any punctuation. A string, or `{ "label", "value" }` so the denial can say "your phone number". |
| `patterns` | Regular expressions (case-insensitive) for what exact text cannot express: `+tag` email variants, a name with an optional middle initial. Same string or object form. |
| `safe_hosts` | Added to the defaults (loopback, private ranges, the Tailscale `100.64.0.0/10` range, `*.ts.net`, `*.local`). Globs (`*.example.com` does not match `example.com` itself) or CIDR ranges. A request that only goes to safe hosts passes. |
| `allow_tools` | Globs of MCP tool names to skip, for tools that talk to your own accounts (searching your own mailbox). |
| `allow_paths` | Globs of file paths whose writes are not checked. |
| `auto_detect` | `false` stops reading the account and git emails. |

Every check also reads the URL-decoded text, so `jane.doe%40example.net`
matches.

## What it checks

**Bash.** The command is split into statements, respecting quotes, `$(...)`
and heredocs. Only a statement that makes a request is checked:

- a network tool: `curl`, `wget`, httpie, `xh`, `nc`, ... including behind
  `timeout`, `sudo`, `xargs`, `env` and the like;
- `gh api`, `gh pr`, `gh issue` and other `gh` subcommands that write to
  GitHub (the target is `$GH_HOST` or github.com);
- a function defined in the same command that runs one;
- an interpreter whose code calls an HTTP library: `python3 -c`,
  `python3 - <<EOF`, `node -e`, or a script file the command runs, which is
  read from disk.

That statement is refused when it, its heredoc, the command piped into it, or
a shell variable or function it uses holds a protected value, or reads one at
run time (`$(git config user.email)`, `git log --format=%ae`), and its target
is not a safe host. Targets come from the arguments with variables and `for`
loop values filled in: URLs, bare hosts (`sec.gov/x`), and anything that
reroutes the request (`-x`/`--proxy`, `--resolve`, `--connect-to`,
`https_proxy=`). A request with any target that cannot be worked out
(`curl "$1"`, an argument that is neither a URL nor a host, an inline script
that builds its URL) counts as unsafe, even when another target is safe. `bash -c`, `eval`,
`ssh host '...'` and `bash script.sh` are followed into.

A commit message, an `echo`, or a heredoc written to a notes file that merely
mentions curl next to an address is not a request and passes.

**Write, Edit, MultiEdit, NotebookEdit.** A code file (by extension, or a `#!`
line) whose new text holds a protected value and which makes a request by the
same rules. This catches a fetch script when it is written, not only when a
later command runs it. Prose, notes and data files are not checked: a resume
full of your phone number is fine.

**WebFetch** (the URL; the prompt never reaches the site), **WebSearch** (the
query), and **every `mcp__*` tool** (its whole input, unless the tool is in
`allow_tools` or its top-level `url`, as in a browser navigate, is a safe
host while no other URL in the input is unsafe and no field names a recipient
or endpoint (`to`, `webhook`, ...); a URL elsewhere in the input, such as a
link in an email body, clears nothing). A browser form fill carries no URL,
so it is refused unless the tool is allowed.

## When it refuses

The session sees a denial like:

> Refused by pii-guard: this Bash call would send your email (gmail) to
> www.sec.gov. Keep the user's personal details out of request headers, URLs,
> bodies and forms. If the site requires a contact for automated clients (SEC
> EDGAR's User-Agent, Crossref's mailto), use hello@yourbrand.example with no
> name; anywhere else, send no contact details at all. If the user asked for
> this exact request, in so many words, put PII_GUARD=allow in the command.

It names the kind of value, never the value, so the transcript does not gain
another copy. The deny carries the fix, so the retry usually succeeds without
you.

To send anyway: `PII_GUARD=allow` anywhere in a Bash command. Other tools have
no per-call override; add the tool to `allow_tools` or the file to
`allow_paths`.

## When the guard itself fails

Since 0.2.0 a call the guard could not check is refused:

- `python3` or the script is missing, the script crashes, or it times out. This
  uses the hook option `"onFailure": "block"`, which needs Claude Code 2.1.295
  or later. Older versions ignore it and let the call through.
- The guard hits a bug of its own while checking a call. The denial says so and
  names the error type.

The first kind stops every shell command, file edit, web fetch, web search and
MCP call until it is fixed. To turn the guard off in the meantime, run this in
an ordinary terminal, then `/reload-plugins` or a new session:

```bash
claude plugin disable pii-guard@tng-toolbox
```

Two problems do not refuse calls: hook input that is not valid JSON, and a
config file that cannot be parsed, which is reported on stderr and ignored
while the detected emails stay protected.

## Limits

This catches accidents, not a session working against you. It reads command
text and the script files a command names; it does not follow data that a
program reads from elsewhere at run time (a config file, a database) unless
the code names a known identity source. A form fill in a browser is refused
outright because the hook cannot see which page it is on. The only complete
answer is an egress proxy that inspects every outbound request; this hook is
the cheap layer that would have stopped every leak in the audit.

Verified against Claude Code 2.1.314: the deny holds in `-p` mode with
`--permission-mode auto`, and inside subagents.

## Tests

```bash
python3 -m unittest pii-guard/tests/test_pii_guard.py -v
```

The cases reproduce the command shapes from the audit (a User-Agent in a
variable reused in a `for` loop, an inline Crossref script, a script written
in one step and run in the next, commit messages that mention an address next
to a link) with synthetic values.
