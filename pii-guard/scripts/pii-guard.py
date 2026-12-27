#!/usr/bin/env python3
"""PreToolUse guard: keep the user's personal details out of outbound requests.

Claude Code puts the signed-in account's email into every session's context,
and the instruction that comes with it ("never send it to an unrelated
service") does not hold: an audit of 2,384 sessions found it in 75 commands
sent to outside hosts, 60 of them in a curl User-Agent (SEC EDGAR, news sites,
APIs) and 15 as a `mailto=` or `email=` query parameter. This hook refuses a
tool call that would send a protected value to a host outside the safe list.

Protected values come from two places:

- detected, unless `auto_detect` is false: the Claude account email
  (`oauthAccount.emailAddress` in `.claude.json`) and the effective
  `git config user.email` for the directory the call runs in;
- listed in the config file: `values` (exact text: a phone number, a street
  address, a full name, a second email) and `patterns` (regular expressions,
  for `+tag` email variants or a name with an optional middle initial). Each
  entry is a string or an object with a `label` the deny reason shows.

Values match ignoring case and runs of whitespace, phone numbers by their
last ten digits, and every check also reads the URL-decoded text (`%40`).

Bash commands are split into statements (quotes, `$(...)` and heredocs
respected). Only a statement that makes a request is checked: a network tool
(curl, wget, httpie, `gh api`/`pr`/`issue`, ...), a function defined in the
command that runs one, or an interpreter (`python3 -c`, `python3 - <<EOF`,
`node -e`, a script file) whose code calls an HTTP library. Such a statement
is refused when it, its heredoc, the command piped into it, or a shell
variable or function it uses holds a protected value or reads one at run
time (`$(git config user.email)`), and its target is not a safe host. Targets
come from the statement's arguments with variables and `for` loop values
expanded: URLs, bare hosts (`sec.gov/x`), and where the request really goes
(`-x`/`--proxy`, `--resolve`, `--connect-to`, `*_proxy` variables). A request
with any target that cannot be worked out (`curl "$1"`, an unknown argument,
an inline script that builds its URL) counts as unsafe; `gh` targets
`$GH_HOST` or github.com. A commit message, an `echo` or a
file write that merely mentions curl and an address is not a request.
`bash -c`, `eval`, `ssh host '...'` and `bash script.sh` are followed into.

Other tools:

- Write, Edit, MultiEdit, NotebookEdit: a code file (by extension or a `#!`
  line) whose new text holds a protected value and which makes a request, by
  the same rules, so a script is caught when it is written and not only when
  a later command runs it. Prose, notes and data files are not checked.
- WebFetch: the URL, unless its host is safe. WebSearch: the query.
- Any `mcp__*` tool: its whole input, unless the tool matches `allow_tools`
  or its top-level `url` (a browser navigate) is a safe host while no other
  URL in the input is unsafe and no field names a recipient or endpoint. A
  URL elsewhere in the input is content and clears nothing. A browser form fill carries no
  URL, so it is refused unless its tool is allowed.

The deny reason names the kind of value (never the value itself, so the
transcript does not gain another copy) and says what to send instead: the
configured `contact`, or nothing.

Put PII_GUARD=allow in a Bash command to send anyway, for a request the user
asked for in so many words. Other tools have no per-call override: the user
adds the tool to `allow_tools` or the file to `allow_paths` (globs).
A call this guard fails to check is refused: an internal error denies it, and
the hook entry sets "onFailure": "block" for a missing script, a crash or a
timeout. Two things do not refuse: input that is not valid JSON, and a config
file that cannot be read, which is reported on stderr and ignored, so detected
values stay protected.

Run `pii-guard.py --check` to print what it loaded, with values masked.

Stdlib only, Python 3.8+.
"""

from __future__ import annotations

import fnmatch
import ipaddress
import itertools
import json
import os
import re
import shlex
import subprocess
import sys
from dataclasses import dataclass, field
from typing import List, Tuple
from urllib.parse import unquote, unquote_plus, urlsplit

BYPASS = re.compile(r"\bPII_GUARD=allow\b")

NETWORK_TOOLS = {
    "curl",
    "wget",
    "http",
    "https",
    "xh",
    "xhs",
    "httpie",
    "aria2c",
    "nc",
    "ncat",
    "netcat",
    "socat",
    "telnet",
    "lynx",
    "w3m",
    "links",
}
GH_REQUESTS = {
    "api",
    "issue",
    "pr",
    "gist",
    "release",
    "repo",
    "secret",
    "variable",
    "search",
    "workflow",
    "run",
    "label",
    "discussion",
}
SHELLS = {"bash", "sh", "zsh", "dash", "ksh"}
INTERPRETER = re.compile(
    r"^(?:python[\d.]*|node|nodejs|deno|bun|ruby|perl|php|pwsh|powershell|tsx|ts-node)$"
)
WRAPPERS = {
    "sudo",
    "env",
    "nice",
    "ionice",
    "nohup",
    "time",
    "command",
    "exec",
    "xargs",
    "timeout",
    "stdbuf",
    "setsid",
    "watch",
    "caffeinate",
    "chronic",
}
KEYWORDS = {
    "do",
    "then",
    "else",
    "elif",
    "if",
    "while",
    "until",
    "!",
    "{",
    "(",
    "time",
    "in",
}

# HTTP clients and sockets inside program code.
LIBRARY = re.compile(
    r"\brequests\.|\burllib\b|\burlopen\b|\bhttpx\b|\baiohttp\b|\bhttp\.client\b"
    r"|\bsmtplib\b|\bsocket\.|\bfetch\s*\(|\baxios\b|\bXMLHttpRequest\b|\bundici\b"
    r"|\bInvoke-(?:WebRequest|RestMethod)\b|\bnet/http\b|\bNet::HTTP\b|\bLWP::"
    r"|\bcurl_exec\b|\bsubprocess\.\w+\(\s*\[?\s*['\"](?:curl|wget)\b"
)

# Ways a command can pick up the user's identity at run time, so the literal
# value never appears in the command text.
RUNTIME_SOURCES = re.compile(
    r"\bgit\s+config\s+(?:-{1,2}\S+\s+)*user\.(?:email|name)\b"
    r"|\bGIT_(?:AUTHOR|COMMITTER)_(?:EMAIL|NAME)\b"
    r"|--(?:pretty|format)=\S*%[ac][eEnN]"
    r"|\boauthAccount\b|\bemailAddress\b"
)
RUNTIME_LABEL = "an identity read at run time (git config, git log, .claude.json)"


def word_set(text: str) -> frozenset[str]:
    return frozenset(text.split())


# Options that take a value, per program, so a value is never read as a
# target and a target is never swallowed as a value. Taken from
# `curl --help all` (8.18.0), `wget --help` (1.25.0) and httpie's
# documented CLI; a long option may also be written `--name=value`.
CURL_SHORT_VALUES = frozenset("AbcCdDeEFhHKmoPQrtTuUwxXyYz")
CURL_LONG_VALUES = word_set(
    "abstract-unix-socket alt-svc aws-sigv4 cacert capath cert cert-type "
    "ciphers config connect-timeout connect-to continue-at cookie cookie-jar "
    "create-file-mode crlfile curves data data-ascii data-binary data-raw "
    "data-urlencode delegation dns-interface dns-ipv4-addr dns-ipv6-addr "
    "dns-servers doh-url dump-header ech egd-file engine etag-compare "
    "etag-save expect100-timeout form form-string ftp-account "
    "ftp-alternative-to-user ftp-method ftp-port ftp-ssl-ccc-mode "
    "happy-eyeballs-timeout-ms haproxy-clientip header help hostpubmd5 "
    "hostpubsha256 hsts interface ip-tos ipfs-gateway json keepalive-cnt "
    "keepalive-time key key-type knownhosts krb libcurl limit-rate local-port "
    "login-options mail-auth mail-from mail-rcpt max-filesize max-redirs "
    "max-time netrc-file noproxy oauth2-bearer output output-dir parallel-max "
    "parallel-max-host pass pinnedpubkey preproxy proto proto-default "
    "proto-redir proxy proxy-cacert proxy-capath proxy-cert proxy-cert-type "
    "proxy-ciphers proxy-crlfile proxy-header proxy-key proxy-key-type "
    "proxy-pass proxy-pinnedpubkey proxy-service-name proxy-tls13-ciphers "
    "proxy-tlsauthtype proxy-tlspassword proxy-tlsuser proxy-user pubkey "
    "quote random-file range rate referer request request-target resolve "
    "retry retry-delay retry-max-time sasl-authzid service-name sigalgs "
    "socks4 socks4a socks5 socks5-gssapi-service socks5-hostname speed-limit "
    "speed-time ssl-sessions stderr telnet-option tftp-blksize time-cond "
    "tls-max tls13-ciphers tlsauthtype tlspassword tlsuser trace trace-ascii "
    "trace-config unix-socket upload-file upload-flags url url-query user "
    "user-agent variable vlan-priority write-out"
)
WGET_SHORT_VALUES = frozenset("eoaiBtOTwQPUlARDIX")
WGET_LONG_VALUES = word_set(
    "accept accept-regex append-output backups base bind-address body-data "
    "body-file ca-certificate ca-directory certificate certificate-type "
    "ciphers compression config connect-timeout crl-file cut-dirs "
    "default-page directory-prefix dns-timeout domains exclude-directories "
    "exclude-domains execute follow-tags ftp-password ftp-user header "
    "http-password http-user ignore-tags include-directories input-file level "
    "limit-rate load-cookies local-encoding method output-document "
    "output-file password pinnedpubkey post-data post-file prefer-family "
    "private-key private-key-type progress proxy-password proxy-user quota "
    "read-timeout referer regex-type reject rejected-log reject-regex "
    "remote-encoding report-speed restrict-file-names retry-on-http-error "
    "save-cookies secure-protocol start-pos timeout tries use-askpass user "
    "user-agent wait waitretry warc-dedup warc-file warc-header warc-max-size "
    "warc-tempdir"
)
HTTPIE_SHORT_VALUES = frozenset("aAopsP")
HTTPIE_LONG_VALUES = word_set(
    "auth auth-type session session-read-only output verify cert cert-key "
    "cert-key-pass proxy timeout max-redirects style print pretty "
    "format-options boundary default-scheme ssl ciphers history-print "
    "response-charset response-mime unsorted"
)
OPTION_TABLES = {
    "curl": (CURL_SHORT_VALUES, CURL_LONG_VALUES),
    "wget": (WGET_SHORT_VALUES, WGET_LONG_VALUES),
}

# Options whose value says where the request really goes.
ROUTING_OPTIONS = word_set(
    "--proxy --preproxy --socks4 --socks4a --socks5 --socks5-hostname "
    "--doh-url --url --connect-to --resolve"
)
REDIRECTION_WORDS = word_set("> >> < &> 2> 1> 2>>")
URL_LIKE = re.compile(r"^[A-Za-z][A-Za-z0-9+.-]*://")
# wgetrc commands (`wget -e name=value`) that route the request, and ones
# that are known not to. wget ignores case, `_` and `-` in the name; any other
# command makes the request unresolved.
WGET_PROXY_COMMANDS = word_set("httpproxy httpsproxy ftpproxy")
WGET_HARMLESS_COMMANDS = word_set(
    "robots useproxy checkcertificate timeout tries waitretry verbose quiet "
    "timestamping continue"
)
HTTP_METHODS = {"GET", "POST", "PUT", "PATCH", "DELETE", "HEAD", "OPTIONS"}
HTTPIE_TOOLS = {"http", "https", "xh", "xhs", "httpie"}
# httpie request items after the URL: `key=value`, `key:=json`, `Header:value`,
# `key==param`, `field@file`.
HTTPIE_ITEM = re.compile(r"^[^/:=@\s]+(?:==|:=@|:=|=@|=|:|@)")
# Input keys that name where an MCP call sends something.
DESTINATION_KEY = re.compile(
    r"^(?:to|cc|bcc|recipients?|webhook\w*|endpoint|callback\w*|channel\w*"
    r"|host|server|domain|address|email)$",
    re.IGNORECASE,
)
PROXY_VARIABLE = re.compile(r"^(?:https?|all|ftp)_proxy$", re.IGNORECASE)
REDIRECTION = re.compile(r"^\d*(?:>>?|<|&>|>&)")
HOST_ARGUMENT = re.compile(
    r"^\[?([A-Za-z0-9.-]+|[0-9A-Fa-f:]+)\]?(?::\d+)?(?:[/?#]\S*)?$"
)

URL = re.compile(r"https?://[^\s'\"<>`\\)*\]$]+", re.IGNORECASE)
HEREDOC = re.compile(r"<<-?\s*(['\"]?)([A-Za-z_][\w.-]*)\1")
ASSIGNMENT = re.compile(r"^([A-Za-z_]\w*)=(.*)$", re.DOTALL)
VARIABLE = re.compile(r"\$\{?([A-Za-z_]\w*)\}?")
FUNCTION_START = re.compile(
    r"(?:^|[\s;&|])(?:function\s+)?([A-Za-z_][\w-]*)\s*\(\)\s*\{"
)

SHELL_SUFFIXES = (".sh", ".bash", ".zsh")
CODE_SUFFIXES = SHELL_SUFFIXES + (
    ".py",
    ".js",
    ".mjs",
    ".cjs",
    ".ts",
    ".tsx",
    ".jsx",
    ".rb",
    ".pl",
    ".php",
    ".go",
    ".rs",
    ".java",
    ".kt",
    ".ps1",
    ".lua",
    ".ipynb",
)
MAX_SCRIPT_BYTES = 512 * 1024
MAX_DEPTH = 4
MAX_EXPANSIONS = 64
WRITE_TOOLS = ("Write", "Edit", "MultiEdit", "NotebookEdit")
CHECKED_TOOLS = ("Bash", "WebFetch", "WebSearch") + WRITE_TOOLS

DEFAULT_SAFE_HOSTS = (
    "localhost",
    "*.localhost",
    "*.local",
    "*.ts.net",
    "127.0.0.0/8",
    "::1",
    "10.0.0.0/8",
    "172.16.0.0/12",
    "192.168.0.0/16",
    "100.64.0.0/10",
)

# (labels of what would be sent, unsafe hosts; empty when the target is unknown)
Finding = Tuple[List[str], List[str]]


@dataclass(frozen=True)
class Protected:
    """One protected value. `label` is what a deny reason may show."""

    label: str
    value: str
    pattern: re.Pattern[str]
    is_pattern: bool = False


@dataclass
class Config:
    values: list[Protected] = field(default_factory=list)
    safe_hosts: list[str] = field(default_factory=lambda: list(DEFAULT_SAFE_HOSTS))
    allow_tools: list[str] = field(default_factory=list)
    allow_paths: list[str] = field(default_factory=list)
    contact: str = ""
    path: str = ""


# ── Configuration ───────────────────────────────────────────────


def config_path() -> str:
    explicit = os.environ.get("PII_GUARD_CONFIG")
    if explicit:
        return os.path.expanduser(explicit)
    base = os.environ.get("XDG_CONFIG_HOME") or os.path.expanduser("~/.config")
    return os.path.join(base, "pii-guard", "config.json")


def value_pattern(value: str) -> re.Pattern[str]:
    """A phone number matches on digits with any punctuation between them;
    anything else matches case-insensitively with flexible whitespace."""
    digits = re.sub(r"\D", "", value)
    compact = re.sub(r"\s", "", value)
    if len(digits) >= 7 and len(digits) >= 0.6 * len(compact):
        core = digits[-10:]
        country_code = r"(?:\+?\d{1,3}\D{0,2})?"
        return re.compile(r"(?<!\d)" + country_code + r"\D{0,2}".join(core) + r"(?!\d)")
    words = value.split()
    return re.compile(r"\s+".join(re.escape(word) for word in words), re.IGNORECASE)


def account_emails() -> list[str]:
    """The signed-in Claude account email, from every `.claude.json` that
    could be the live one."""
    candidates = [
        os.path.expanduser("~/.claude.json"),
        os.path.expanduser("~/.claude/.claude.json"),
    ]
    config_dir = os.environ.get("CLAUDE_CONFIG_DIR")
    if config_dir:
        candidates.insert(
            0, os.path.join(os.path.expanduser(config_dir), ".claude.json")
        )
    found: list[str] = []
    for candidate in candidates:
        try:
            with open(candidate, encoding="utf-8") as handle:
                account = json.load(handle).get("oauthAccount") or {}
        except (OSError, ValueError, AttributeError):
            continue
        email = account.get("emailAddress") if isinstance(account, dict) else None
        if isinstance(email, str) and email:
            found.append(email)
    return found


def git_email(cwd: str) -> str:
    try:
        result = subprocess.run(
            ["git", "-C", cwd, "config", "user.email"],
            capture_output=True,
            text=True,
            timeout=3,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return ""
    return result.stdout.strip() if result.returncode == 0 else ""


def string_list(raw: object, key: str, path: str) -> list[str]:
    if raw is None:
        return []
    if not isinstance(raw, list) or not all(isinstance(item, str) for item in raw):
        print(
            f"pii-guard: {path}: '{key}' must be a list of strings; ignored",
            file=sys.stderr,
        )
        return []
    return [item for item in raw if item.strip()]


def labelled_entries(
    raw: object, key: str, kind: str, path: str
) -> list[tuple[str, str]]:
    """Entries of `values` or `patterns`: a string, or {"label": ..., kind: ...}."""
    if raw is None:
        return []
    if not isinstance(raw, list):
        print(f"pii-guard: {path}: '{key}' must be a list; ignored", file=sys.stderr)
        return []
    entries: list[tuple[str, str]] = []
    for number, item in enumerate(raw, start=1):
        label = f"protected {kind} #{number} from {path}"
        if isinstance(item, dict):
            text = item.get(kind)
            if isinstance(item.get("label"), str) and item["label"].strip():
                label = "your " + item["label"].strip()
        else:
            text = item
        if isinstance(text, str) and text.strip():
            entries.append((label, text))
        else:
            print(
                f"pii-guard: {path}: {key} entry #{number} has no '{kind}' text; ignored",
                file=sys.stderr,
            )
    return entries


def load_config(cwd: str) -> Config:
    path = config_path()
    raw: dict[str, object] = {}
    if os.path.exists(path):
        try:
            with open(path, encoding="utf-8") as handle:
                loaded = json.load(handle)
            if isinstance(loaded, dict):
                raw = loaded
            else:
                print(
                    f"pii-guard: {path}: expected a JSON object; ignored",
                    file=sys.stderr,
                )
        except (OSError, ValueError) as error:
            print(f"pii-guard: {path}: {error}; ignored", file=sys.stderr)

    labelled: list[tuple[str, str]] = []
    if raw.get("auto_detect", True) is not False:
        labelled += [("the Claude account email", email) for email in account_emails()]
        labelled.append(("git user.email", git_email(cwd)))
    labelled += labelled_entries(raw.get("values"), "values", "value", path)

    merged: dict[str, list[str]] = {}
    originals: dict[str, str] = {}
    for label, value in labelled:
        key = " ".join(value.lower().split())
        if not key:
            continue
        originals.setdefault(key, value)
        if label not in merged.setdefault(key, []):
            merged[key].append(label)

    protected = [
        Protected(" / ".join(labels), originals[key], value_pattern(originals[key]))
        for key, labels in merged.items()
    ]
    for label, source in labelled_entries(
        raw.get("patterns"), "patterns", "pattern", path
    ):
        try:
            protected.append(
                Protected(
                    label, source, re.compile(source, re.IGNORECASE), is_pattern=True
                )
            )
        except re.error as error:
            print(
                f"pii-guard: {path}: pattern '{label}' does not compile ({error}); ignored",
                file=sys.stderr,
            )

    contact = raw.get("contact")
    return Config(
        values=protected,
        safe_hosts=list(DEFAULT_SAFE_HOSTS)
        + string_list(raw.get("safe_hosts"), "safe_hosts", path),
        allow_tools=string_list(raw.get("allow_tools"), "allow_tools", path),
        allow_paths=[
            os.path.expanduser(item)
            for item in string_list(raw.get("allow_paths"), "allow_paths", path)
        ],
        contact=contact.strip() if isinstance(contact, str) else "",
        path=path,
    )


# ── Matching ────────────────────────────────────────────────────


def readings(text: str) -> list[str]:
    """The text as written plus its URL-decoded forms (`%40`, `+`, and a
    second round for double encoding)."""
    once = unquote(text)
    return [text, once, unquote_plus(text), unquote(once)]


def matched_labels(text: str, values: list[Protected]) -> list[str]:
    forms = readings(text)
    return [
        value.label
        for value in values
        if any(value.pattern.search(form) for form in forms)
    ]


def unique(items: list[str]) -> list[str]:
    return list(dict.fromkeys(items))


def url_hosts(text: str) -> list[str]:
    hosts: list[str] = []
    for form in readings(text):
        for match in URL.finditer(form):
            try:
                host = urlsplit(match.group(0)).hostname
            except ValueError:
                host = None
            if host:
                hosts.append(host.rstrip("."))
    return unique(hosts)


def host_is_safe(host: str, safe_hosts: list[str]) -> bool:
    host = host.lower()
    try:
        address = ipaddress.ip_address(host)
    except ValueError:
        address = None
    for entry in safe_hosts:
        entry = entry.strip().lower()
        if address is not None and "/" in entry:
            try:
                if address in ipaddress.ip_network(entry, strict=False):
                    return True
            except ValueError:
                continue
        elif fnmatch.fnmatchcase(host, entry):
            return True
    return False


# ── Shell commands ──────────────────────────────────────────────


@dataclass
class Statement:
    text: str = ""
    bodies: list[str] = field(default_factory=list)
    piped: bool = False


def split_statements(command: str) -> list[Statement]:
    """Split on unquoted newlines, `;`, `&` and `|`, outside `$(...)`. A
    heredoc body belongs to the statement that opened it; comments are
    dropped."""
    statements: list[Statement] = []
    current = Statement()
    chars: list[str] = []
    pending: list[tuple[str, Statement]] = []
    quote = ""
    depth = 0
    index = 0
    length = len(command)

    def finish(next_piped: bool) -> Statement:
        current.text = "".join(chars).strip()
        if current.text or current.bodies:
            statements.append(current)
        chars.clear()
        return Statement(piped=next_piped)

    while index < length:
        char = command[index]
        if char == "\\" and quote != "'" and index + 1 < length:
            chars.append(command[index : index + 2])
            index += 2
            continue
        if quote:
            if char == quote:
                quote = ""
            chars.append(char)
            index += 1
            continue
        if char in "'\"`":
            quote = char
            chars.append(char)
            index += 1
            continue
        if command.startswith("$(", index):
            depth += 1
            chars.append("$(")
            index += 2
            continue
        if char == ")" and depth:
            depth -= 1
            chars.append(char)
            index += 1
            continue
        if char == "#" and (index == 0 or command[index - 1] in " \t\n;&|("):
            end = command.find("\n", index)
            index = length if end == -1 else end
            continue
        if depth == 0:
            if command.startswith("<<", index) and not command.startswith("<<<", index):
                opener = HEREDOC.match(command, index)
                if opener:
                    pending.append((opener.group(2), current))
                    chars.append(opener.group(0))
                    index = opener.end()
                    continue
            if char == "\n":
                index += 1
                for delimiter, owner in pending:
                    lines: list[str] = []
                    while index < length:
                        end = command.find("\n", index)
                        end = length if end == -1 else end
                        line = command[index:end]
                        index = end + 1
                        if line.strip() == delimiter:
                            break
                        lines.append(line)
                    owner.bodies.append("\n".join(lines))
                pending.clear()
                current = finish(False)
                continue
            if char in ";&|":
                is_pipe = (
                    char == "|"
                    and not command.startswith("||", index)
                    and (index == 0 or command[index - 1] != "|")
                )
                current = finish(is_pipe)
                index += 1
                continue
        chars.append(char)
        index += 1
    finish(False)
    return statements


def substitutions(text: str) -> list[str]:
    """The commands inside `$(...)` and backticks."""
    found: list[str] = []
    index = text.find("$(")
    while index != -1:
        depth = 0
        for end in range(index + 1, len(text)):
            if text[end] == "(":
                depth += 1
            elif text[end] == ")":
                depth -= 1
                if depth == 0:
                    found.append(text[index + 2 : end])
                    break
        index = text.find("$(", index + 2)
    found += re.findall(r"`([^`]+)`", text)
    return found


def shell_words(text: str) -> list[str]:
    # Bash drops backslash-newline before splitting; shlex would keep the
    # newline as a word of its own, which then looks like an unknown target.
    text = text.replace("\\\n", " ")
    try:
        return shlex.split(text, comments=False)
    except ValueError:
        return text.split()


def command_index(words: list[str]) -> int | None:
    """Index of the word that names the program, past assignments, shell
    keywords and wrappers such as `timeout 30` or `uv run`."""
    index = 0
    while index < len(words):
        word = words[index].lstrip("({")
        base = os.path.basename(word)
        if not word or ASSIGNMENT.match(word) or word in KEYWORDS:
            index += 1
        elif base in WRAPPERS:
            index += 1
            while index < len(words) and (
                words[index].startswith("-") or re.match(r"^\d", words[index])
            ):
                index += 1
        elif (
            base in ("uv", "uvx", "poetry", "pipx")
            and index + 1 < len(words)
            and words[index + 1] == "run"
        ):
            index += 2
            while index < len(words) and words[index].startswith("-"):
                index += 1
        else:
            return index
    return None


def function_definitions(command: str) -> tuple[str, dict[str, str]]:
    """The command without its `name() { ... }` definitions, and their
    bodies. Braces are balanced so `${VAR}` inside a body is kept whole."""
    bodies: dict[str, str] = {}
    remaining = command
    match = FUNCTION_START.search(remaining)
    while match:
        depth = 1
        position = match.end()
        while position < len(remaining) and depth:
            if remaining[position] == "{":
                depth += 1
            elif remaining[position] == "}":
                depth -= 1
            position += 1
        bodies[match.group(1)] = remaining[match.end() : position - 1]
        remaining = remaining[: match.start()] + "\n" + remaining[position:]
        match = FUNCTION_START.search(remaining)
    return remaining, bodies


def read_file(path: str) -> str:
    try:
        if os.path.isfile(path) and os.path.getsize(path) <= MAX_SCRIPT_BYTES:
            with open(path, encoding="utf-8", errors="replace") as handle:
                return handle.read()
    except OSError:
        pass
    return ""


def is_shell_program(path: str, text: str) -> bool:
    first_line = text.split("\n", 1)[0]
    return path.endswith(SHELL_SUFFIXES) or bool(
        re.match(r"#!.*\b(?:ba|z|da|k)?sh\b", first_line)
    )


def bare_host(word: str) -> list[str]:
    """The host of a scheme-less target such as `sec.gov/x` or
    `127.0.0.1:8080`; nothing for a word that is not one."""
    match = HOST_ARGUMENT.match(word)
    if not match:
        return []
    host = match.group(1)
    if "." in host or ":" in host or host == "localhost":
        return [host.rstrip(".")]
    return []


SHORT_ALIASES = {
    "curl": {"-x": "--proxy", "-K": "--config"},
    "wget": {"-e": "--execute", "-i": "--input-file"},
}


def parse_arguments(
    program: str, args: list[str]
) -> tuple[list[tuple[str, str]], list[str]]:
    """Split a network tool's arguments into (option, value) pairs and
    positional words with that program's own option table, reading short
    clusters the way getopt does: the first value-taking flag consumes the
    rest of the word, or the next word when nothing follows. A program with
    no table keeps every non-option word positional, so nothing is skipped."""
    if program in HTTPIE_TOOLS:
        table: tuple[frozenset[str], frozenset[str]] | None = (
            HTTPIE_SHORT_VALUES,
            HTTPIE_LONG_VALUES,
        )
    else:
        table = OPTION_TABLES.get(program)
    options: list[tuple[str, str]] = []
    positionals: list[str] = []
    words = iter(args)
    for word in words:
        if word in REDIRECTION_WORDS:
            next(words, None)
            continue
        if REDIRECTION.match(word):
            continue
        if word == "--":
            positionals.extend(words)
            break
        if not word.startswith("-") or word == "-":
            positionals.append(word)
            continue
        if table is None:
            continue
        short_values, long_values = table
        if word.startswith("--"):
            name, has_inline, inline = word[2:].partition("=")
            # wget and httpie accept a unique prefix of a long option. Prefixes
            # are not expanded (that needs every flag, not just these tables):
            # an unknown `--name=value` is unresolved, and the word after an
            # unknown `--name` stays a positional target.
            if name in long_values:
                options.append(("--" + name, inline if has_inline else next(words, "")))
            elif program != "curl" and any(
                known.startswith(name) for known in long_values
            ):
                # A shortened value option (`--input` for `--input-file`): its
                # value could be anything, so the request is unresolved.
                options.append(("--unresolved", ""))
            elif has_inline and program != "curl":
                # An unknown `--name=value` could be anything; curl rejects
                # the `=` form outright, so only other programs get here.
                options.append(("--unresolved", inline))
            else:
                options.append(("--" + name, ""))
            continue
        letters = word[1:]
        for position, letter in enumerate(letters):
            if letter in short_values:
                options.append(
                    ("-" + letter, letters[position + 1 :] or next(words, ""))
                )
                break
            options.append(("-" + letter, ""))
    return options, positionals


def routing_hosts(option: str, value: str) -> list[str]:
    """Hosts named by a proxy, `--resolve host:port:addr` or
    `--connect-to host:port:target:port` value."""
    if option == "--resolve":
        parts = value.split(":", 2)
        addresses = parts[2].split(",") if len(parts) == 3 else []
        return [a.strip("[]") for a in addresses if a.strip("[]")]
    if option == "--connect-to":
        parts = value.split(":")
        return [parts[2].strip("[]")] if len(parts) >= 3 and parts[2] else []
    return url_hosts(value) or url_hosts("http://" + value.split("://")[-1])


class ShellScan:
    """Walks one Bash command and collects the requests that would send a
    protected value somewhere unsafe."""

    def __init__(self, config: Config, cwd: str, root: str) -> None:
        self.config = config
        self.cwd = cwd
        self.root = root
        self.assigned: dict[str, list[str]] = {}
        self.tainted: dict[str, list[str]] = {}
        self.senders: set[str] = set()
        self.carriers: dict[str, list[str]] = {}
        self.findings: list[Finding] = []

    def labels_in(self, text: str) -> list[str]:
        labels = matched_labels(text, self.config.values)
        if RUNTIME_SOURCES.search(text):
            labels.append(RUNTIME_LABEL)
        for name in VARIABLE.findall(text):
            labels += self.tainted.get(name, [])
        return unique(labels)

    def scan(self, command: str, depth: int = 0) -> None:
        if depth > MAX_DEPTH:
            # Too deep to follow: refuse rather than wave a value through.
            labels = self.labels_in(command)
            if labels:
                self.findings.append((labels, []))
            return
        command, functions = function_definitions(command)
        statements = split_statements(command)
        for statement in statements:
            self.collect_assignments(statement.text)
        for body in functions.values():
            for statement in split_statements(body):
                self.collect_assignments(statement.text)
        self.taint()
        for name, body in functions.items():
            if any(
                self.request_kind(statement) for statement in split_statements(body)
            ):
                self.senders.add(name)
            self.carriers[name] = self.labels_in(body)
        previous: Statement | None = None
        for statement in statements:
            self.scan_statement(statement, previous if statement.piped else None, depth)
            previous = statement

    def collect_assignments(self, text: str) -> None:
        words = shell_words(text)
        if len(words) >= 3 and words[0] == "for" and words[2] == "in":
            self.assigned.setdefault(words[1], []).extend(words[3:])
            return
        for word in words:
            if word in (
                "export",
                "local",
                "declare",
                "readonly",
                "typeset",
            ) or word.startswith("-"):
                continue
            assignment = ASSIGNMENT.match(word)
            if not assignment:
                break
            self.assigned.setdefault(assignment.group(1), []).append(
                assignment.group(2)
            )

    def taint(self) -> None:
        """Mark variables whose value holds a protected value, following
        `B="$A ..."` chains."""
        for _ in range(3):
            for name, values in self.assigned.items():
                labels = unique(
                    [label for value in values for label in self.labels_in(value)]
                )
                if labels:
                    self.tainted[name] = labels

    def request_kind(self, statement: Statement) -> str:
        """'tool', 'gh' or 'sender' when the statement itself makes a request."""
        words = shell_words(statement.text)
        index = command_index(words)
        if index is None:
            return ""
        program = os.path.basename(words[index])
        if program in NETWORK_TOOLS:
            return "tool"
        if (
            program == "gh"
            and index + 1 < len(words)
            and words[index + 1] in GH_REQUESTS
        ):
            return "gh"
        if program in self.senders:
            return "sender"
        return ""

    def expand(self, word: str) -> list[str]:
        """The word with known variables (assignments, `for` values) filled in."""
        names = [name for name in VARIABLE.findall(word) if name in self.assigned]
        if not names:
            return [word]
        results: list[str] = []
        choices = [self.assigned[name][:MAX_EXPANSIONS] for name in names]
        for combination in itertools.islice(
            itertools.product(*choices), MAX_EXPANSIONS
        ):
            expanded = word
            for name, value in zip(names, combination):
                expanded = re.sub(
                    r"\$\{?" + re.escape(name) + r"\}?(?!\w)",
                    lambda _m, v=value: v,
                    expanded,
                )
            results.append(expanded)
        return results

    def targets(self, args: list[str], program: str) -> tuple[list[str], bool]:
        """(hosts the request goes to, whether some target could not be
        worked out). Every positional argument counts, and one that is
        neither a URL nor a bare host makes the request unresolved. Proxies,
        `--resolve`, `--connect-to`, wget's `-e http_proxy=`, wget's `-i` file (always unresolved),
        `*_proxy` variables, and any option value that is itself a URL count
        too."""
        hosts: list[str] = []
        unresolved = False

        def add(word: str, option: str = "") -> None:
            nonlocal unresolved
            for expanded in self.expand(word):
                if option:
                    found = routing_hosts(option, expanded)
                else:
                    if program in HTTPIE_TOOLS and expanded.startswith(":"):
                        expanded = "localhost" + expanded
                    found = url_hosts(expanded) or bare_host(expanded)
                hosts.extend(found)
                unresolved = unresolved or not found

        for name, values in self.assigned.items():
            if PROXY_VARIABLE.match(name):
                for value in values:
                    add(value, "--proxy")
        options, positionals = parse_arguments(program, args)
        for name, value in options:
            name = SHORT_ALIASES.get(program, {}).get(name, name)
            if name in ROUTING_OPTIONS:
                add(value, name)
            elif name == "--config":
                unresolved = True  # a curl config file can set the URL and proxy
            elif name == "--unresolved":
                unresolved = True
            elif name == "--execute":
                command, _, setting = value.partition("=")
                command = re.sub(r"[_-]", "", command.strip().lower())
                if command in WGET_PROXY_COMMANDS:
                    add(setting.strip(), "--proxy")
                elif command not in WGET_HARMLESS_COMMANDS:
                    unresolved = True
            elif name == "--input-file":
                unresolved = True  # the file can change between this check and the run
            elif URL_LIKE.match(value):
                add(value)
        if program in HTTPIE_TOOLS:
            # httpie: `[METHOD] URL [ITEM...]`, where METHOD is any all-letters
            # first word followed by another word.
            if len(positionals) >= 2 and positionals[0].isalpha():
                positionals = positionals[1:]
            if positionals:
                add(positionals[0])
            for item in positionals[1:]:
                separator = HTTPIE_ITEM.match(item)
                key = item[: separator.end()] if separator else ""
                if separator and "." not in key and "://" not in item:
                    continue
                add(item)
        else:
            for word in positionals:
                add(word)
        return unique(hosts), unresolved

    def report(self, labels: list[str], hosts: list[str], unresolved: bool) -> None:
        """Record a request carrying `labels`. A target that could not be
        worked out is never safe; the command's other outside URLs only make
        the deny reason more specific."""
        if not labels:
            return
        if unresolved or not hosts:
            candidates = unique(hosts + url_hosts(self.root))
            self.findings.append(
                (
                    labels,
                    [
                        h
                        for h in candidates
                        if not host_is_safe(h, self.config.safe_hosts)
                    ],
                )
            )
            return
        unsafe = [
            host for host in hosts if not host_is_safe(host, self.config.safe_hosts)
        ]
        if unsafe:
            self.findings.append((labels, unsafe))

    def scan_statement(
        self, statement: Statement, previous: Statement | None, depth: int
    ) -> None:
        for inner in substitutions(statement.text):
            self.scan(inner, depth + 1)
        words = shell_words(statement.text)
        index = command_index(words)
        if index is None:
            return
        word = words[index].lstrip("({")
        program = os.path.basename(word)
        args = [arg.rstrip(")}") for arg in words[index + 1 :]]
        stdin = statement.bodies + (
            (previous.bodies + [previous.text]) if previous else []
        )
        payload = "\n".join([statement.text] + stdin)

        if program == "cd" and args and "$" not in args[0]:
            self.cwd = os.path.join(self.cwd, os.path.expanduser(args[0]))
            return
        if program in SHELLS or program in ("source", "."):
            self.scan_shell(program, args, stdin, depth)
            return
        if program == "eval":
            self.scan(" ".join(args), depth + 1)
            return
        if program == "ssh":
            positional = [arg for arg in args if not arg.startswith("-")]
            if len(positional) >= 2:
                self.scan(" ".join(positional[1:]), depth + 1)
            return

        kind = self.request_kind(statement)
        if kind == "gh":
            # gh talks to one host; URLs in a --body are text, not targets.
            self.report(
                self.labels_in(payload),
                [os.environ.get("GH_HOST") or "github.com"],
                False,
            )
            return
        if kind:
            hosts, unresolved = self.targets(args, program)
            labels = self.labels_in(payload) + (
                self.carriers.get(program, []) if kind == "sender" else []
            )
            self.report(unique(labels), hosts, unresolved or kind == "sender")
            return

        code, path = self.program_code(word, program, args, stdin)
        if not code:
            return
        if is_shell_program(path, code):
            self.scan(code, depth + 1)
            return
        if LIBRARY.search(code):
            self.report(self.labels_in(payload + "\n" + code), url_hosts(code), False)

    def scan_shell(
        self, program: str, args: list[str], stdin: list[str], depth: int
    ) -> None:
        if "-c" in args:
            position = args.index("-c")
            if position + 1 < len(args):
                self.scan(args[position + 1], depth + 1)
            return
        positional = [arg for arg in args if not arg.startswith("-")]
        if positional:
            self.scan(
                read_file(os.path.join(self.cwd, os.path.expanduser(positional[0]))),
                depth + 1,
            )
        elif program in SHELLS:
            for text in stdin:
                self.scan(text, depth + 1)

    def program_code(
        self, word: str, program: str, args: list[str], stdin: list[str]
    ) -> tuple[str, str]:
        """(code, its file path or '') for an interpreter or a script run
        directly; ('', '') when the statement runs something else."""
        if "/" in word or program.endswith(CODE_SUFFIXES):
            path = os.path.join(self.cwd, os.path.expanduser(word))
            return read_file(path), path
        if not INTERPRETER.match(program):
            return "", ""
        for flag in ("-c", "-e", "--eval", "-p", "--print"):
            if flag in args:
                position = args.index(flag)
                return (args[position + 1] if position + 1 < len(args) else ""), ""
        skip_next = False
        for arg in args:
            if skip_next:
                skip_next = False
                continue
            if arg in ("-m", "-W", "-X", "--require", "-r"):
                skip_next = True
                continue
            if arg == "-":
                break
            if not arg.startswith("-"):
                path = os.path.join(self.cwd, os.path.expanduser(arg))
                return read_file(path), path
        return "\n".join(stdin), ""


def bash_problem(command: str, cwd: str, config: Config) -> Finding | None:
    if BYPASS.search(command):
        return None
    scan = ShellScan(config, cwd, command)
    scan.scan(command)
    return merge_findings(scan.findings)


def merge_findings(findings: list[Finding]) -> Finding | None:
    if not findings:
        return None
    labels = unique([label for found, _ in findings for label in found])
    hosts = unique([host for _, found in findings for host in found])
    return labels, hosts


# ── File edits ──────────────────────────────────────────────────


def written_text(tool_input: dict[str, object]) -> str:
    pieces = [tool_input.get(key) for key in ("content", "new_string", "new_source")]
    edits = tool_input.get("edits")
    if isinstance(edits, list):
        pieces += [edit.get("new_string") for edit in edits if isinstance(edit, dict)]
    return "\n".join(piece for piece in pieces if isinstance(piece, str))


def write_problem(
    tool: str, tool_input: dict[str, object], cwd: str, config: Config
) -> Finding | None:
    """A code file edit that would leave a program sending a protected value.
    The value has to be in the new text; the request can be anywhere in the
    file, so adding an address to an existing fetch script is caught."""
    path = tool_input.get("file_path") or tool_input.get("notebook_path")
    path = (
        os.path.realpath(os.path.join(cwd, os.path.expanduser(path)))
        if isinstance(path, str) and path
        else ""
    )
    # realpath first, so `allowed/../elsewhere.py` cannot borrow an allowance.
    if path and any(
        fnmatch.fnmatchcase(path, os.path.normpath(pattern))
        for pattern in config.allow_paths
    ):
        return None
    new_text = written_text(tool_input)
    code = (
        new_text if tool == "Write" or not path else read_file(path) + "\n" + new_text
    )
    if not path.endswith(CODE_SUFFIXES) and not code.startswith("#!"):
        return None
    scan = ShellScan(config, os.path.dirname(path) or cwd, code)
    if not scan.labels_in(new_text):
        return None
    if is_shell_program(path, code):
        scan.scan(code)
        return merge_findings(scan.findings)
    if not LIBRARY.search(code):
        return None
    scan.report(scan.labels_in(new_text), url_hosts(code), False)
    return merge_findings(scan.findings)


# ── Other tools ─────────────────────────────────────────────────


def input_problem(text: str, config: Config, always_external: bool) -> Finding | None:
    labels = matched_labels(text, config.values)
    if not labels:
        return None
    if always_external:
        return labels, []
    hosts = url_hosts(text)
    if not hosts:
        return labels, []
    unsafe = [host for host in hosts if not host_is_safe(host, config.safe_hosts)]
    return (labels, unsafe) if unsafe else None


def problem_for(
    tool: str, tool_input: dict[str, object], cwd: str, config: Config
) -> Finding | None:
    if tool == "Bash":
        command = tool_input.get("command")
        return bash_problem(command, cwd, config) if isinstance(command, str) else None
    if tool in WRITE_TOOLS:
        return write_problem(tool, tool_input, cwd, config)
    if tool == "WebFetch":
        url = tool_input.get("url")
        return (
            input_problem(url, config, always_external=False)
            if isinstance(url, str)
            else None
        )
    if tool == "WebSearch":
        query = tool_input.get("query")
        return (
            input_problem(query, config, always_external=True)
            if isinstance(query, str)
            else None
        )
    if tool.startswith("mcp__"):
        return mcp_problem(tool, tool_input, config)
    return None


def mcp_problem(
    tool: str, tool_input: dict[str, object], config: Config
) -> Finding | None:
    """Only a safe top-level `url` (a browser navigate) can clear an MCP call,
    and only when no other URL in the input is unsafe and no field names a
    recipient or endpoint. A URL in content cannot vouch for the call."""
    if any(fnmatch.fnmatchcase(tool, pattern) for pattern in config.allow_tools):
        return None
    text = json.dumps(tool_input, ensure_ascii=False)
    labels = matched_labels(text, config.values)
    if not labels:
        return None
    url = tool_input.get("url")
    if not isinstance(url, str) or not url_hosts(url):
        return labels, []
    everything = unique(url_hosts(url) + url_hosts(text))
    unsafe = [host for host in everything if not host_is_safe(host, config.safe_hosts)]
    if unsafe:
        return labels, unsafe
    if any(DESTINATION_KEY.match(key) for key in input_keys(tool_input)):
        return labels, []
    return None


def input_keys(value: object) -> list[str]:
    """Every dict key in a tool input, at any depth."""
    if isinstance(value, dict):
        return [str(key) for key in value] + [
            key for item in value.values() for key in input_keys(item)
        ]
    if isinstance(value, list):
        return [key for item in value for key in input_keys(item)]
    return []


# ── Output ──────────────────────────────────────────────────────


def contact_advice(contact: str) -> str:
    if contact:
        return (
            "If the site requires a contact for automated clients (SEC EDGAR's "
            f"User-Agent, Crossref's mailto), use {contact} with no name; "
            "anywhere else, send no contact details at all."
        )
    return (
        "Send no contact details at all. If the site requires one (SEC EDGAR's "
        "User-Agent, Crossref's mailto), ask the user which address to use."
    )


def deny_reason(tool: str, labels: list[str], hosts: list[str], config: Config) -> str:
    destination = ", ".join(hosts) if hosts else "a host this guard cannot work out"
    action = f"this {tool} call would send "
    if tool == "Bash":
        override = (
            "If the user asked for this exact request, in so many words, put "
            "PII_GUARD=allow in the command."
        )
    elif tool in WRITE_TOOLS:
        action = f"this {tool} would leave a program that sends "
        override = (
            "Have the program take the contact from an argument or environment "
            "variable instead. If the user asked for this exact file, tell them; "
            f"they can allow it by adding its path to allow_paths in {config.path}."
        )
    else:
        override = (
            "If the user asked for this exact request, tell them; they can "
            f"allow the tool by adding '{tool}' to allow_tools in {config.path}."
        )
    return (
        "Refused by pii-guard: "
        + action
        + "; ".join(labels)
        + f" to {destination}. Keep the user's personal details out of request "
        "headers, URLs, bodies and forms. "
        + contact_advice(config.contact)
        + " "
        + override
    )


def mask(value: Protected) -> str:
    if value.is_pattern:
        return f"(pattern, {len(value.value)} chars)"
    return re.sub(r"(?<=\w)\w", "*", value.value)


def check() -> int:
    config = load_config(os.getcwd())
    print(
        f"config: {config.path}"
        + ("" if os.path.exists(config.path) else " (not found, defaults only)")
    )
    print(f"contact: {config.contact or '(none: denials say to send no contact)'}")
    print("protected values:")
    for value in config.values:
        print(f"  {mask(value)}  <- {value.label}")
    print("safe hosts: " + ", ".join(config.safe_hosts))
    print("allowed tools: " + (", ".join(config.allow_tools) or "(none)"))
    print("allowed paths: " + (", ".join(config.allow_paths) or "(none)"))
    return 0


def main() -> int:
    if sys.argv[1:] == ["--check"]:
        return check()
    try:
        payload = json.load(sys.stdin)
    except ValueError:
        return 0
    if not isinstance(payload, dict):
        return 0
    tool = payload.get("tool_name")
    tool_input = payload.get("tool_input")
    if not isinstance(tool, str) or not isinstance(tool_input, dict):
        return 0
    if tool not in CHECKED_TOOLS and not tool.startswith("mcp__"):
        return 0
    cwd = payload.get("cwd") if isinstance(payload.get("cwd"), str) else os.getcwd()
    try:
        config = load_config(cwd)
        problem = problem_for(tool, tool_input, cwd, config)
    except Exception as error:  # noqa: BLE001 - an unchecked call must not go out
        return deny(failure_reason(tool, error))
    if problem is None:
        return 0
    labels, hosts = problem
    return deny(deny_reason(tool, labels, hosts, config))


def failure_reason(tool: str, error: Exception) -> str:
    # The type only: the message can quote the call, protected values included.
    return (
        f"Refused by pii-guard: it failed while checking this {tool} call "
        f"({type(error).__name__}), so the call was not checked. This is a bug in "
        "the guard, not a finding about the call. Tell the user; they can turn the "
        "guard off with `claude plugin disable pii-guard@tng-toolbox`."
    )


def deny(reason: str) -> int:
    json.dump(
        {
            "hookSpecificOutput": {
                "hookEventName": "PreToolUse",
                "permissionDecision": "deny",
                "permissionDecisionReason": reason,
            }
        },
        sys.stdout,
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
