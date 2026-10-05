// Tour: the small signals. None of these starts a model turn.
//
// `$.ui.status(text)` puts text in the status line until `undefined` clears it.
// `$.ui.toast(text)` shows it for a few seconds, top right, under the mod's
// name. `$.ui.log(text)` adds a dim line to the transcript; with
// `{ to: 'debug' }` it goes to the debug log alone. `$.ui.notice(tool_use_id,
// text)` annotates one tool row in the transcript. `$.ui.ask(question,
// options)` asks the person through the AskUserQuestion dialog and resolves
// the label chosen; it rejects when dismissed, and in a `-p` run, so wrap it.
//
// The Bash hook shows the observe-after pattern: `await next(e)` runs the
// tool, then the hook reads the result. A result is `{ deny }` (refused by a
// hook above), `{ result, text, isReadOnly? }` (answered) or `{ isError: true,
// text }` (the tool reported an error). The matcher `{ tool: 'Bash' }` narrows
// `e`, so `e.command` is typed.

import { atom, read, update } from 'claude-code'
import type { On } from 'claude-code'

import { frame } from '../pane'
import { addTab } from '../state'

const tab = atom({ plugin: 'mod-kitchen-sink', key: 'tab' } as const, 'about')

export function registerSignals(on: On): void {
  addTab({ id: 'signals', label: 'Signals', hotkey: '3' })

  on('tool.call', { tool: 'Bash' }, async ($, e, next) => {
    const ran = await next(e)
    const hasFailed = ran.deny === undefined && ran.isError === true
    $.ui.status(hasFailed ? `failed: ${e.command.slice(0, 40)}` : undefined)
    if (hasFailed) {
      $.ui.notice(e.tool_use_id, 'kitchen-sink: this call failed; the status line says so')
    }
    return ran
  })

  on('ui.render', { component: 'Pane', requestId: 'sink' }, async ($, e, next) => {
    if ((await read($, tab)) !== 'signals') return next(e)

    const t = $.ui.resolve(e)
    const { Box, Text, Button } = t
    const body = (
      <Box flexDirection="column">
        <Text>{'Each button fires one signal. Watch the status line, the top right corner, and the transcript.'}</Text>
        <Box flexDirection="row" columnGap={2} marginTop={1}>
          <Button key="toast" label="Toast" hotkey="t" onPress={() => $.ui.toast('A toast from the kitchen sink')} />
          <Button key="status-on" label="Status on" hotkey="s" onPress={() => $.ui.status('kitchen-sink: status set')} />
          <Button key="status-off" label="Status off" hotkey="o" onPress={() => $.ui.status(undefined)} />
          <Button key="log" label="Log" hotkey="l" onPress={() => $.ui.log('A dim line from the kitchen sink')} />
          <Button
            key="ask"
            label="Ask"
            hotkey="k"
            onPress={async () => {
              try {
                const answer = await $.ui.ask('Which signal is the loudest?', ['Toast', 'Status', 'Log'])
                $.ui.toast(`You said: ${answer}`)
              } catch {
                $.ui.toast('Dismissed')
              }
            }}
          />
        </Box>
        <Text dimColor>{'Run a Bash command that fails (false, say) and the status line names it.'}</Text>
      </Box>
    )
    return frame(t, e, 'signals', id => update($, tab, () => id), body)
  })
}
