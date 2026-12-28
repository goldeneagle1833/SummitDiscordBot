import { describe, expect, it } from 'vitest'
import { upcomingWithin, mapsUrl, eventPlace, addDays } from '../publicEvents'
import { confirmedDateError } from '../ConfirmedDateForm'

const now = new Date(2027, 2, 10) // Mar 10, 2027

describe('upcomingWithin', () => {
  const events = [
    { id: 1, store: 'B', confirmed_date: '2027-03-20' },
    { id: 2, store: 'A', confirmed_date: '2027-03-10' },
    { id: 3, store: 'C', confirmed_date: '2027-05-05' }, // 8 weeks = May 5 inclusive
    { id: 4, store: 'D', confirmed_date: '2027-05-06' }, // too far
    { id: 5, store: 'E', confirmed_date: '2027-03-09' }, // past
    { id: 6, store: 'F', confirmed_date: null, event_date: '2027-03-15' }, // not confirmed
  ]
  it('keeps confirmed events from today through 8 weeks, soonest first', () => {
    expect(upcomingWithin(events, 56, now).map((e) => e.id)).toEqual([2, 1, 3])
  })
  it('adds days across months', () => {
    expect(addDays('2027-03-10', 56)).toBe('2027-05-05')
  })
})

describe('event helpers', () => {
  it('builds a Google Maps link from the address', () => {
    expect(mapsUrl({ address: '1 Main St, Waterloo, IA' })).toBe(
      'https://www.google.com/maps/search/?api=1&query=1%20Main%20St%2C%20Waterloo%2C%20IA'
    )
  })
  it('shows Town, State', () => {
    expect(eventPlace({ city: 'Waterloo', state: 'IA' })).toBe('Waterloo, IA')
  })
})

describe('confirmedDateError', () => {
  it('accepts a real day and blank', () => {
    expect(confirmedDateError('2027-04-17', now)).toBeNull()
    expect(confirmedDateError('', now)).toBeNull()
  })
  it.each(['2027-02-30', '2027-13-01', '04/17/2027', '2025-12-31', '2030-01-01'])('refuses %s', (v) => {
    expect(confirmedDateError(v, now)).toBeTruthy()
  })
})
