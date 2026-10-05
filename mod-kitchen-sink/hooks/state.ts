// Shared plumbing for the tours: the pane's id, the `$.state` atoms, the tab
// list and the per-turn scratch. Tours import from here; nothing here hooks an
// event, and nothing here takes `$`.
//
// Three validator rules shape this file and the whole mod. The validator reads
// the module's source statically, so that a session knows every event, call
// and state key before loading it; each rule exists so that scan can work.
//
// 1. A module may hook an event WITHOUT a matcher only once. So each unmatched
//    event is owned by exactly one tour: `session.start` by lifecycle,
//    `tool.call` by state, `prompt.submit` and `turn.complete` by band. Hooks
//    with a matcher may repeat, which is how every tab tour owns its own
//    `ui.render { component: 'Pane', requestId }` hook.
// 2. `$` may be passed only to a function declared at the top of the SAME
//    file. So there is no list of callbacks that receive `$`; a tour that needs
//    `$` hooks the event itself, and shared helpers take the element table or
//    plain values instead (see pane.tsx).
// 3. `read`, `update` and `derive` take an atom written in the SAME file: a
//    literal `{ plugin, key }` or a const made by `atom(...)` there. An atom
//    imported from here would not scan. So each tour declares the atoms it
//    uses; two files declaring the same `plugin` and `key` name the same
//    value, and the contract in `types/index.d.ts` types it once.

import type { RenderInput } from 'claude-code'

/** The pane's id: what `$.ui.open` names and what the render matcher narrows on. */
export const PANE = 'sink'

/**
 * Scratch for the turn in flight: reset at `prompt.submit` by the band tour,
 * bumped at `tool.call` by the state tour, read at `turn.complete`. A module
 * variable on purpose; losing it on a reload costs one turn's band.
 */
export const perTurn = { tools: 0 }

/** The `ui.render` input a Pane hook receives, narrowed to the Pane component. */
export type PaneInput = Extract<RenderInput, { component: 'Pane' }>

/** One tab of the pane: its id (what the `tab` atom holds), label and hotkey. */
export type Tab = {
  id: string
  label: string
  /** One digit or lowercase letter; pressed while the pane holds the keyboard. */
  hotkey: string
}

/**
 * The tabs, in the order the tours registered them. A module variable is fine
 * here: a reload re-runs `register`, which rebuilds the list.
 */
export const tabs: Tab[] = []

export function addTab(entry: Tab): void {
  tabs.push(entry)
}
