// Display-only readings of a snapshot, shared by panels and sound cues. They use
// the server's per-player, technology-adjusted costs and never decide legality.

import type { Cue } from './sound'
import type { Colour, HistoryEntry, Snapshot } from './types'

export const other = (c: Colour): Colour => (c === 'white' ? 'black' : 'white')
const cap = (s: string) => s[0].toUpperCase() + s.slice(1)

/** The side whose controls are shown: the human against an AI, the side to move between two humans. */
export function actingColour(s: Snapshot): Colour {
  return s.mode === 'local' ? s.active : s.human
}

/** Engine name for a difficulty id, e.g. "Boreas Commander" (ids are the lower-case difficulty names). */
export function engineName(preset: string): string {
  return `Boreas ${cap(preset)}`
}

/** How a side is named: "You" against an AI, colours between humans, engine names when spectating. */
export function seatName(s: Snapshot, colour: Colour): string {
  const seat = s.seats[colour]
  if (seat.type === 'ai') return engineName(seat.preset)
  if (s.mode === 'online') return colour === s.human ? 'You' : 'Your opponent'
  return s.mode === 'versus' ? 'You' : cap(colour)
}

/** This side's next heating, read from the server's outlook (coal now plus income, before further spending). */
export function coalOutlook(s: Snapshot, colour: Colour) {
  const p = s.players[colour]
  const o = p.heating_outlook
  const worstHeating = Math.max(...o.costs.map((c) => c.heating))
  const unpaid = o.p_unpaid > 0 // the next heating may go unpaid
  const freeze = unpaid && o.freezes_if_unpaid // and that would freeze the king
  const producing = s.factories.filter((f) => f.owner === colour && f.order && f.order.remaining > 0).length
  const worstProduction = producing * Math.max(...o.costs.map((c) => p.production_upkeep[c.weather]))
  const pause = !unpaid && producing > 0 && o.available < worstHeating + worstProduction
  const low = !unpaid && !pause && p.inventory.coal < 3 * Math.max(...Object.values(p.heating))
  return { worstHeating, unpaid, freeze, pUnpaid: o.p_unpaid, pause, low }
}

/** Sound cues for plies the client has not seen yet, in order. */
export function plyCues(plies: HistoryEntry[]): Cue[][] {
  return plies.map((h) => {
    const cues: Cue[] = []
    const a = h.action
    if (a.type === 'move') cues.push(h.events.some((e) => e.type === 'capture') ? 'capture' : 'move')
    else if (a.type === 'build') cues.push('build')
    else if (a.type === 'manufacture') cues.push('order')
    else cues.push('research')
    if (h.events.some((e) => e.type === 'deployed')) cues.push('steam')
    if (h.check) cues.push('check')
    return cues
  })
}
