// The state contract. Every value this mod keeps in `$.state` is declared here,
// under the mod's own name, and `claude plugin validate` holds every `$.state`
// key the module names to this file. Hooks import the value types from it
// (`import type { Turn } from '../types'`), so the contract is the one place
// they are written.
//
// Why `$.state` and not module variables: a hot reload re-runs `register` in a
// fresh environment, so a module variable starts over; `$.state` is the host's
// and stays. A render hook may read state (which subscribes it to redraws) but
// never writes it; writes come from handlers and other events.

/** What the band remembers about the last completed turn. */
export type Turn = {
  seconds: number
  tools: number
  reason: string
}

declare module 'claude-code' {
  interface PluginState {
    'mod-kitchen-sink': {
      /** Which tab the /sink pane shows; a tour's id. */
      tab: string
      /** Tool calls seen in the main conversation since the mod loaded. */
      count: number
      /** The last turn's stats, or null before the first turn ends. */
      lastTurn: Turn | null
      /** Whether the person pressed Hide on the band. */
      isBandHidden: boolean
    }
  }
}
