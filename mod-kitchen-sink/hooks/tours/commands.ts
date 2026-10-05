// Tour: answering slash commands.
//
// A `command.run` hook with the matcher `{ command: '<name>' }` answers the
// command the lifecycle tour registered. Its result is `{ text?, context? }`:
// `text` prints as the command's output row and the model reads it too;
// `context` is notes only the model reads, recorded after the row. Returning
// `{}` prints nothing (a pane is the answer). A hook that returns `next(e)`
// does not answer, and the engine then says the command had no answer.

import { atom, read, update } from 'claude-code'
import type { On } from 'claude-code'

import { PANE, tabs } from '../state'

const tab = atom({ plugin: 'mod-kitchen-sink', key: 'tab' } as const, 'about')
const count = atom({ plugin: 'mod-kitchen-sink', key: 'count' } as const, 0)

export function registerCommands(on: On): void {
  on('command.run', { command: 'sink' }, async ($, e) => {
    // `e.args` is everything typed after the name, '' when nothing was.
    const wanted = e.args.trim()
    if (wanted !== '' && tabs.some(entry => entry.id === wanted)) {
      await update($, tab, () => wanted)
    }

    // Opened from something the person did (this command), the pane seats at
    // any width. `focus` hands it the keyboard, so the tab hotkeys work at
    // once; `closeOnEscape` makes Esc close it rather than only return the
    // keys. Both accept only `true`.
    const placed = await $.ui.open({
      id: PANE,
      title: 'Kitchen sink',
      focus: true,
      closeOnEscape: true,
    })

    // A pane opened unasked (from a timer, say) needs 144 terminal columns and
    // answers `isPlaced: false` below that. Opened from a command it is placed,
    // but the check is the habit to keep.
    if (!placed.isPlaced) {
      return { text: `The pane was not placed: ${placed.reason ?? 'no reason given'}.` }
    }
    return {}
  })

  on('command.run', { command: 'sink-now' }, async $ => ({
    text: `Tool calls since the mod loaded: ${await read($, count)}`,
  }))
}
