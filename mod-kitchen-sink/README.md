# mod-kitchen-sink

A teaching mod for Claude Code: one commented tour per capability of the mods
API (function hooks), driven from a `/sink` pane. Not a product. Read the tours,
press the buttons, crib the idioms.

Written against Claude Code 2.1.289 (the mods API is early access and moves
between releases). Status: first cut, under construction.

## Try it

```bash
claude --plugin-dir ./mod-kitchen-sink
```

Then `/sink` opens the pane. Digits switch tabs while the pane holds the
keyboard; Esc closes it. `/sink-now` answers even while a turn runs.

## Tours

| Tour | File | Shows |
| --- | --- | --- |
| Lifecycle | `hooks/tours/lifecycle.ts` | `session.start`, `$.command.register` with `argumentHint` and `immediate`, `$.ui.log`, the one-unmatched-hook rule |
| Commands | `hooks/tours/commands.ts` | `command.run` with `e.args`, `{ text }` vs `{}`, `$.ui.open` with `focus` and `closeOnEscape`, the `isPlaced` check |
| About | `hooks/tours/about.tsx` | the `Markdown` element; the fallback tab |
| State | `hooks/tours/state.tsx` | `$.state` atoms with a contract, `read`, `update`, an observe hook on `tool.call` |
| Signals | `hooks/tours/signals.tsx` | `$.ui.status`, `$.ui.toast`, `$.ui.log`, `$.ui.notice`, `$.ui.ask`, observing a tool result |
| Band | `hooks/tours/band.tsx` | `prompt.submit`, `turn.complete`, the `AbovePrompt` band, `$.ui.toast`, reading `options` |
| Pane helper | `hooks/pane.tsx` | `ui.render` on a Pane, `$.ui.resolve`, the tab bar, `e.props.bodyColumns` |

Planned: elements (Code, diff, Input, Select, Link, Raster), tool deny and
rewrite, a registered tool, prompt rewrite and suggest, `turn.step`,
`session.measure`, `session.compact`, store and clock, model calls, process,
fs and http, agents and audio, and a test per tour.

## Gotchas met while building it

- **One unmatched hook per event per module.** `on('tool.call', hook)` in two
  files fails the whole load; `claude plugin validate` names both sites. Hooks
  with a matcher (`{ tool: 'Bash' }`, `{ command: 'sink' }`) may repeat, even
  with the same matcher. Hence one owner per unmatched event, and one Pane
  render hook per tab tour.
- **`$` reaches only functions declared at the top of the hook's own file.**
  Passing `$` to a callback from a list, or to a helper in another file, is
  refused. Shared helpers take the element table (`$.ui.resolve(e)`) or plain
  values; closures that use `$` are made in the hook's file.
- **An atom is read only from the file that declares it.** `read($, tab)` with
  `tab` imported from another file is refused; each tour declares the atoms it
  uses with `atom({ plugin, key } as const, initial)`. Two files naming the
  same key share the value; the contract types it once.
- **The validator follows imports**, so one file per tour is fine, but it reads
  `$.noun.method(...)` and `on("event", ...)` off the source: never alias `$`,
  never compute an event name, never rename the `$` parameter.
- **Module variables reset on every reload**; anything a drawing shows belongs
  in `$.state` (session) or `$.store` (across sessions).

## Layout

```
mod-kitchen-sink/
  .claude-plugin/plugin.json   manifest, userConfig, types
  hooks/hooks.json             names the one module
  hooks/register.tsx           table of contents: imports and calls each tour
  hooks/state.ts               pane id, $.state atoms, the tab list, the rules
  hooks/pane.tsx               the frame helper every tab tour draws through
  hooks/tours/*.ts(x)          one tour per file
  types/index.d.ts             the $.state contract
```

## Options

Set in `/config` (rows under the mod's name) or `pluginConfigs` in settings.

| Option | Type | Default | Used by |
| --- | --- | --- | --- |
| `tone` | `terse` or `chatty` | `terse` | the band |
| `longTurnSeconds` | number, min 5 | 120 | the band's toast |

## Checks

```bash
claude plugin validate ./mod-kitchen-sink   # what the engine reads: hooks, calls, state
tsc -p ./mod-kitchen-sink                   # after a first load lays .claude-plugin/types/
claude plugin test ./mod-kitchen-sink       # the *.test.ts files (none yet)
```

`claude plugin test` from a directory with no mod tells you whether mods can
load at all: `no hooks module to load` means yes; `turned off in this process`
means Anthropic has them off remotely for the account, and nothing local turns
them on. The flag is fetched per account and can change between runs.
