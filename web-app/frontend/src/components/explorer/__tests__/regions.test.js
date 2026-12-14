import { describe, it, expect } from 'vitest'
import { regionIdsOf, regionOptions, regionLabel } from '../regions'

describe('regions', () => {
  it('puts a US state in its region', () => {
    expect(regionIdsOf({ state: 'MI', country: 'USA' })).toEqual(['great-lakes'])
    expect(regionIdsOf({ state: 'ga', country: '' })).toEqual(['southeast'])
  })

  it('lets a state sit in two regions', () => {
    expect(regionIdsOf({ state: 'MT', country: 'USA' })).toEqual(['northwest', 'upper-plains'])
  })

  it('catches unlisted states and other countries', () => {
    expect(regionIdsOf({ state: 'RI', country: 'USA' })).toEqual(['other-us'])
    expect(regionIdsOf({ state: 'Ontario', country: 'Canada' })).toEqual(['outside-us'])
    expect(regionLabel('outside-us')).toBe('Outside US')
    expect(regionIdsOf({ state: 'PA', country: 'U.S' })).toEqual(['heartland'])
    expect(regionIdsOf({ state: 'PA', country: 'Untied States' })).toEqual(['heartland'])
  })

  it('counts applications per region and hides empty catch-alls', () => {
    const options = regionOptions([
      { state: 'MI', country: 'USA' }, { state: 'IL', country: 'USA' }, { state: 'TX', country: '' },
    ])
    expect(options.find((r) => r.id === 'great-lakes').count).toBe(2)
    expect(options.find((r) => r.id === 'northeast').count).toBe(0)
    expect(options.some((r) => r.id === 'outside-us')).toBe(false)
  })
})
