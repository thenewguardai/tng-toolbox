// Tour: state.
//
// `$.state` holds named values for the session, each with a version; they
// survive a hot reload (module variables do not) and reset on /clear, /resume
// and /branch. The helpers come from 'claude-code': `atom(ref, initial)`,
// `read($, atom)` while drawing, `update($, atom, fn)` from a handler or another
// event. `update` reads, applies and writes with a version check, and retries
// on a miss, so two presses before the redraw both land. A render hook may
// read state (which subscribes it) but never writes it: `$.state.set` while
// drawing is denied.
//
// The counter is fed by an observe hook on every tool call: `tool.call`
// without a matcher sees each one, in the main conversation and in every
// subagent's (`e.agentId` names the subagent's loop). Counting only the main
// conversation keeps the number meaningful. This is the module's one
// unmatched `tool.call` hook (a second fails the load), so it also bumps the
// band's per-turn scratch.

import { atom, read, update } from 'claude-code'
import type { On } from 'claude-code'

import { frame } from '../pane'
import { addTab, perTurn } from '../state'

// An atom is a typed reference to one `$.state` value plus its initial value.
// `plugin` and `key` are string literals so the validator can match them
// against the contract in `types/index.d.ts`. Declared in the file that reads
// them (state.ts, rule 3); another file naming the same key names the same value.
const tab = atom({ plugin: 'mod-kitchen-sink', key: 'tab' } as const, 'about')
const count = atom({ plugin: 'mod-kitchen-sink', key: 'count' } as const, 0)

export function registerState(on: On): void {
  addTab({ id: 'state', label: 'State', hotkey: '2' })

  on('tool.call', async ($, e, next) => {
    if (e.agentId === undefined) {
      perTurn.tools += 1
      await update($, count, n => n + 1)
    }
    // Observe: let the call run as it would have.
    return next(e)
  })

  on('ui.render', { component: 'Pane', requestId: 'sink' }, async ($, e, next) => {
    if ((await read($, tab)) !== 'state') return next(e)

    const t = $.ui.resolve(e)
    const { Box, Text, Button } = t
    const n = await read($, count)
    const body = (
      <Box flexDirection="column">
        <Text>{`Tool calls in the main conversation since load: ${n}`}</Text>
        <Box flexDirection="row" columnGap={2} marginTop={1}>
          {/* Writes from handler closures, never from the render pass. */}
          <Button key="add" label="Add one" hotkey="a" onPress={() => update($, count, v => v + 1)} />
          <Button key="reset" label="Reset" hotkey="r" onPress={() => update($, count, () => 0)} />
        </Box>
        <Text dimColor>
          {'Reload the mod (save any file) and the number stays: it lives in $.state, not in the module.'}
        </Text>
      </Box>
    )
    return frame(t, e, 'state', id => update($, tab, () => id), body)
  })
}
