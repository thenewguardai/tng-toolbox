// Tour: session.start, command registration, and the rule that shapes this
// mod's layout.
//
// A module may hook an event WITHOUT a matcher only once. `on('session.start',
// hook)` in two tour files fails the whole load; `claude plugin validate`
// reports "registered twice without a matcher" and names both sites. Events
// with a matcher may be hooked many times (`command.run { command }`,
// `ui.render { component }`, `tool.call { tool }`): each matcher is a distinct
// registration. So this file owns `session.start` and does everything the mod
// needs at start; the state tour owns the unmatched `tool.call`; the band
// tour owns `prompt.submit` and `turn.complete`.
//
// `session.start` fires once when the session is ready, is awaited before the
// first prompt (so a command registered here is listed by turn one), and fires
// again after every hot reload, since a reload is a fresh load of the module.
// `e.cwd` is the session's directory; `e.isInteractive` is false under
// `claude -p`.
//
// `$.command.register({ name, description, argumentHint?, immediate? })` adds
// `/<name>` to the typeahead and `/help`. The `command.run` hooks that answer
// these live in the commands tour.
//
// `$.ui.log(text)` adds a dim line to the transcript; with `{ to: 'debug' }` it
// goes to the debug log alone (`claude --debug`). The first line is how you
// know a reload took.

import type { On } from 'claude-code'

export function registerLifecycle(on: On): void {
  on('session.start', async ($, e, next) => {
    await $.command.register({
      name: 'sink',
      description: 'Open the kitchen-sink tour pane',
      // Drawn dim after the name in the typeahead.
      argumentHint: '[tab]',
    })
    await $.command.register({
      name: 'sink-now',
      description: 'Report the tool-call count, even while a turn runs',
      // Without `immediate`, a command typed mid-turn waits for the turn to
      // end. With it, the hook runs at once and must not assume the turn's
      // state (a tool may be mid-call).
      immediate: true,
    })

    $.ui.log('mod-kitchen-sink loaded; /sink opens the tour pane')
    $.ui.log(`session.start: cwd ${e.cwd}, interactive ${e.isInteractive}`, { to: 'debug' })

    return next(e)
  })
}
