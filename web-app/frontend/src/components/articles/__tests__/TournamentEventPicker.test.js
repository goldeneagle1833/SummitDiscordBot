import { describe, expect, it } from 'vitest'
import { matchEvents } from '../TournamentEventPicker'

const EVENTS = [
  { folder: 'Cold Foil Heros 3 30 2026', name: 'Cold Foil Heros', event_date_display: 'Mar 30, 2026' },
  { folder: 'Aus Store Championship 3 28 2026', name: 'Aus Store Championship', event_date_display: 'Mar 28, 2026', tag: 'Local' },
]

describe('matchEvents', () => {
  it('needs something typed', () => {
    expect(matchEvents(EVENTS, '  ')).toEqual([])
  })
  it('matches every word anywhere, any case', () => {
    expect(matchEvents(EVENTS, 'foil COLD').map((e) => e.name)).toEqual(['Cold Foil Heros'])
  })
  it('matches dates and tags', () => {
    expect(matchEvents(EVENTS, 'mar 2026')).toHaveLength(2)
    expect(matchEvents(EVENTS, 'local').map((e) => e.name)).toEqual(['Aus Store Championship'])
  })
  it('finds nothing for an unknown event', () => {
    expect(matchEvents(EVENTS, 'nationals')).toEqual([])
  })
})
