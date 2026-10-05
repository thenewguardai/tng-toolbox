// The pane, as a helper every tab tour calls.
//
// A pane is drawn by a `ui.render` hook on `{ component: 'Pane' }`, matched
// also on `requestId`, the id `$.ui.open` gave it, so other mods' panes are
// left alone. Each tab tour owns such a hook: it reads the `tab` atom, returns
// `next(e)` when another tab is active, else resolves the element table and
// returns its tree wrapped in `frame`. That read subscribes the hook, so a
// tab button's `update` of `tab` redraws the pane with no `$.ui.invalidate`.
//
// Elements are not globals: `$.ui.resolve(e)` hands back the table for
// `e.surface` (terminal, desktop, vscode, mobile) and JSX compiles against the
// global `h`. A tree that does not validate (an element the surface lacks, a
// prop it does not take) is not drawn: the engine draws its own and the
// transcript says why while the folder hot-reloads.
//
// This helper takes the table and `e`, never `$`: the validator lets `$` reach
// only functions declared at the top of the file that holds the hook. The tab
// buttons' handler is a closure the calling tour made with its own `$`.
//
// Size to `e.props.bodyColumns`, the box the pane draws into, which is
// narrower than the viewport while the pane is docked beside the transcript.

import type { ElementTable, RenderElement } from 'claude-code'

import { tabs } from './state'
import type { PaneInput } from './state'

export function frame(
  t: ElementTable,
  e: PaneInput,
  activeId: string,
  onPick: (id: string) => void,
  body: RenderElement,
): RenderElement {
  const { Box, Text, Button } = t
  return (
    <Box flexDirection="column">
      <Box flexDirection="row" columnGap={2}>
        {tabs.map(entry => (
          // `plain` draws `1: About` instead of `[ About ]`; `dimColor` marks
          // the tabs not shown. The press runs the tour's closure.
          <Button
            key={`tab-${entry.id}`}
            label={entry.label}
            hotkey={entry.hotkey}
            plain
            dimColor={entry.id !== activeId}
            onPress={() => onPick(entry.id)}
          />
        ))}
      </Box>
      <Text dimColor>
        {`${e.props.bodyColumns} columns, ${e.props.placement}, focus ${e.props.isFocused ? 'yes' : 'no'}. Digits switch tabs, Esc closes.`}
      </Text>
      <Box marginTop={1}>{body}</Box>
    </Box>
  )
}
