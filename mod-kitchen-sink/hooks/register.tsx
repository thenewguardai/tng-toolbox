// mod-kitchen-sink: the table of contents.
//
// `hooks/hooks.json` names exactly one module, this one. It imports one file
// per tour and calls each tour's register function in turn. Read the tours in
// the order below; each is self-contained and commented as a lesson.
//
// `register(on, options)` runs once when the mod loads and again on every hot
// reload. `on(event, matcher?, hook)` adds a hook; every hook is `($, e, next)`:
// `$` is the engine interface, `e` the event's frozen input, `next(e)` runs the
// plugins beneath and then the engine's own behaviour. A hook has three
// outcomes: observe (`return next(e)`), answer (return a result without `next`),
// or rewrite (`next({ ...e, field })`).
//
// `options` carries the values of the `userConfig` fields in plugin.json, with
// defaults filled in; a tour that reads one coerces it, since every field
// arrives as `string | number | boolean | readonly string[]`.
//
// Two validator rules shape the layout (hooks/state.ts has the long form): a
// module hooks an event without a matcher only once, and `$` reaches only
// functions declared at the top of the hook's own file.

import type { Register } from 'claude-code'

import { registerLifecycle } from './tours/lifecycle'
import { registerAbout } from './tours/about'
import { registerState } from './tours/state'
import { registerBand } from './tours/band'
import { registerSignals } from './tours/signals'
import { registerCommands } from './tours/commands'

export const register: Register = (on, options) => {
  // Owns session.start: registers the commands and logs the load line.
  registerLifecycle(on)

  // Tab tours, in the order the tab bar shows them. About is the fallback.
  registerAbout(on)
  registerState(on)
  registerSignals(on)

  // Not a tab: the band above the prompt.
  registerBand(on, options)

  // Answers /sink and /sink-now.
  registerCommands(on)
}
