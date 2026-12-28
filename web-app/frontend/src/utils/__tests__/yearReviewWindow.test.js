import { describe, expect, it } from 'vitest'
import { reviewYearFor } from '../yearReviewWindow'

describe('reviewYearFor', () => {
  it('is open in December and January only', () => {
    expect(reviewYearFor(new Date(Date.UTC(2026, 11, 10)))).toBe(2026)
    expect(reviewYearFor(new Date(Date.UTC(2027, 0, 31)))).toBe(2026)
    for (let m = 1; m <= 10; m += 1) expect(reviewYearFor(new Date(Date.UTC(2027, m, 15)))).toBeNull()
  })
})
