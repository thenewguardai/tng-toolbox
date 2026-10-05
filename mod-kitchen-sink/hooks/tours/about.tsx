// Tour: the About tab, and the fallback for an unknown tab.
//
// It shows a Markdown element: drawn as an assistant reply would be (headings,
// lists, tables, code fences, links), at most 10,000 characters, with `text`
// as its one prop. It takes no children.
//
// Every tab tour hooks the pane with the same matcher and answers only for its
// own tab. This one also answers when the `tab` atom names no known tab (a
// stale value after a tour was renamed, say), so the pane never falls through
// to the engine with nothing to draw, which would close it.

import { atom, read, update } from 'claude-code'
import type { On } from 'claude-code'

import { frame } from '../pane'
import { addTab, tabs } from '../state'

// Declared here, not imported: the validator reads an atom only from the file
// that uses it (state.ts, rule 3). Same plugin and key, same value.
const tab = atom({ plugin: 'mod-kitchen-sink', key: 'tab' } as const, 'about')

const ABOUT = `## mod-kitchen-sink

One tab per tour. Press the digit beside a tab while the pane holds the
keyboard (it does right after \`/sink\`; otherwise ctrl+x then Tab, or click).
Esc closes the pane.

| Tab | What it shows | Hooks and calls |
| --- | --- | --- |
| About | this page | \`Markdown\` |
| State | a tool-call counter kept in \`$.state\` | \`tool.call\`, \`atom\`, \`read\`, \`update\` |
| Signals | status line, toast, log, notice, ask | \`$.ui.status\`, \`$.ui.toast\`, \`$.ui.log\`, \`$.ui.notice\`, \`$.ui.ask\` |

Not a tab: the **band** above the prompt reports the last turn (\`prompt.submit\`,
\`turn.complete\`, \`ui.render AbovePrompt\`), and \`/sink-now\` answers mid-turn
(\`immediate: true\`).

Source: \`hooks/tours/*.ts(x)\`, one file per tour, read top to bottom.`

export function registerAbout(on: On): void {
  addTab({ id: 'about', label: 'About', hotkey: '1' })

  // The matcher's values are literals: the validator resolves consts from this
  // file only, and an imported `PANE` would scan as `requestId=?`.
  on('ui.render', { component: 'Pane', requestId: 'sink' }, async ($, e, next) => {
    const current = await read($, tab)
    const isKnown = tabs.some(entry => entry.id === current)
    if (current !== 'about' && isKnown) return next(e)

    const t = $.ui.resolve(e)
    const { Markdown } = t
    return frame(t, e, 'about', id => update($, tab, () => id), <Markdown text={ABOUT} />)
  })
}
