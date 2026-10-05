// Tour: the band above the prompt, and the turn events that feed it.
//
// `turn.start` fires as a model turn begins (`e.turnId`, and `e.text` for a
// typed prompt, '' for a turn started another way); `turn.complete` when it
// ends (`e.reason` is answer, aborted, refusal or error, and `e.usage` what it
// cost). Both are observed here: `return next(e)` after taking a note.
//
// Gotcha met live: the first cut stamped the start at `prompt.submit`, and the
// first turn after the mod loaded was started by a notification, not a typed
// prompt, so no prompt was submitted and the band showed the epoch as seconds.
// Every turn has a `turn.start`; not every turn has a `prompt.submit`.
//
// The band is a `ui.render` hook on `{ component: 'AbovePrompt' }`. It is one
// site shared by every mod: return a tree to draw, or `next(e)` to draw
// nothing. Skip it while a survey is up (`e.props.hasSurvey`). Size to
// `e.props.bodyColumns`.
//
// The per-turn scratch (`startedAt` here, `perTurn.tools` in state.ts) is
// module variables on purpose: losing it on a reload costs one turn's band.
// The result goes to the `lastTurn` atom, which survives the reload. The tool
// count is not hooked here: the state tour owns the module's one unmatched
// `tool.call` hook (a second one fails the load) and bumps `perTurn` for us.
//
// `options` is read here: `tone` (a picker in /config) and `longTurnSeconds`.
// Every option arrives as a union type, so coerce before use.

import { atom, read, update } from 'claude-code'
import type { On, PluginOptions } from 'claude-code'

import type { Turn } from '../../types'
import { perTurn } from '../state'

const lastTurn = atom(
  { plugin: 'mod-kitchen-sink', key: 'lastTurn' } as const,
  null as Turn | null,
)
const isBandHidden = atom({ plugin: 'mod-kitchen-sink', key: 'isBandHidden' } as const, false)

export function registerBand(on: On, options: PluginOptions): void {
  const isChatty = options.tone === 'chatty'
  const longTurnSeconds = Number(options.longTurnSeconds) || 120

  let startedAt = 0

  on('turn.start', async ($, e, next) => {
    startedAt = await $.clock.now()
    perTurn.tools = 0
    return next(e)
  })

  on('turn.complete', async ($, e, next) => {
    // A subagent's turn ends with its own turn.complete; the band is about
    // the main conversation.
    if (e.agentId !== undefined) return next(e)

    // A zero stamp means the mod loaded mid-turn: report nothing rather than
    // the epoch.
    const seconds = startedAt === 0 ? 0 : Math.round(((await $.clock.now()) - startedAt) / 1000)
    const turn: Turn = { seconds, tools: perTurn.tools, reason: e.reason }
    await update($, lastTurn, () => turn)

    // A toast is a few seconds of text under the mod's name, top right. It
    // starts no turn and needs no redraw.
    if (seconds > longTurnSeconds) {
      $.ui.toast(`That turn took ${seconds}s`)
    }
    return next(e)
  })

  on('ui.render', { component: 'AbovePrompt' }, async ($, e, next) => {
    const turn = await read($, lastTurn)
    const isQuiet = e.props.hasSurvey || turn === null || (await read($, isBandHidden))
    if (isQuiet) return next(e)

    const { Box, Button, Text } = $.ui.resolve(e)
    const detail = isChatty
      ? `, ended by ${turn.reason}, band ${e.props.bodyColumns} columns`
      : ''

    return (
      <Box flexDirection="row" columnGap={1}>
        <Text dimColor>{`Last turn: ${turn.seconds}s, ${turn.tools} tool calls${detail}`}</Text>
        <Button key="hide" label="Hide" plain hotkey="h" onPress={() => update($, isBandHidden, () => true)} />
      </Box>
    )
  })
}
