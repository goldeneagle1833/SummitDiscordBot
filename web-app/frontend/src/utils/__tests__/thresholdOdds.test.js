import { describe, it, expect } from 'vitest'
import { chanceAtLeast, sitesSeen, buildThresholdOdds, siteValue } from '../thresholdOdds'

const C = (n, k) => { let r = 1; for (let i = 1; i <= k; i++) r = (r * (n - k + i)) / i; return r }

const site = (name, thresholds, quantity = 1) => ({ name, type: 'Site', thresholds, quantity })
const spell = (name, cost, thresholds, quantity = 1) => ({ name, type: 'Minion', cost, thresholds, quantity })

describe('thresholdOdds', () => {
  it('counts sites seen per play style', () => {
    expect(sitesSeen(1)).toBe(5)
    expect(sitesSeen(5)).toBe(8)
    expect(sitesSeen(7)).toBe(9)
    expect(sitesSeen(3, { style: 'aggro' })).toBe(6)
    expect(sitesSeen(2, { style: 'pathfinder' })).toBe(2)
    expect(sitesSeen(5, { seerLooks: true })).toBe(10)
    expect(sitesSeen(10)).toBe(11)
  })

  it('matches the worked example: 12 water sources, double water on turn 5, mid-range = 92.7%', () => {
    const cards = [site('Spring River', { water: 1 }, 12), site('Arid Desert', { fire: 1 }, 18), spell('Giant Shark', 5, { water: 2 })]
    const water = buildThresholdOdds(cards)[0]
    expect(water.rows[1].probs[4]).toBeCloseTo(0.9273, 4)
  })

  it('matches plain hypergeometric odds for one source', () => {
    const groups = [{ value: 1, count: 16 }, { value: 0, count: 14 }]
    const p = chanceAtLeast(groups, 3, 1, 2)
    expect(p[1]).toBeCloseTo(1 - C(14, 3) / C(30, 3), 10)
    // only one site can be played on turn 1
    expect(p[2]).toBe(0)
  })

  it('only counts the best sites you could have played', () => {
    const groups = [{ value: 1, count: 16 }, { value: 0, count: 14 }]
    const p = chanceAtLeast(groups, 4, 2, 2)
    // at least two fire among 4 seen
    const atLeast2 = 1 - (C(14, 4) + 16 * C(14, 3)) / C(30, 4)
    expect(p[2]).toBeCloseTo(atLeast2, 10)
  })

  it('treats Valley of Delight as any element', () => {
    expect(siteValue({ name: 'Valley of Delight', thresholds: {} }, 'Fire')).toBe(1)
    expect(siteValue({ name: 'Annual Fair', thresholds: {} }, 'Fire')).toBe(0)
  })

  it('builds rows only for elements the spellbook needs, with first cast turn', () => {
    const cards = [
      site('Arid Desert', { fire: 1 }, 15),
      site('Spring River', { water: 1 }, 15),
      spell('Fire Thing', 2, { fire: 1 }),
      spell('Big Fire', 4, { fire: 2 }),
    ]
    const out = buildThresholdOdds(cards)
    expect(out.map((e) => e.element)).toEqual(['Fire'])
    expect(out[0].sources).toBe(15)
    expect(out[0].rows).toHaveLength(4)
    expect(out[0].rows[2].firstTurn).toBe(null)
    expect(out[0].rows[1].firstTurn).toBe(4)
    expect(out[0].rows[0].probs).toHaveLength(8)
    // odds go up each turn
    const r = out[0].rows[0].probs
    for (let i = 1; i < r.length; i++) expect(r[i]).toBeGreaterThanOrEqual(r[i - 1])
  })

  it('gives Elementalist one free threshold of each element', () => {
    const cards = [site('Arid Desert', { fire: 1 }, 30), spell('X', 3, { water: 2 })]
    const out = buildThresholdOdds(cards, { avatarName: 'Elementalist' })
    expect(out[0].rows[0].probs.every((p) => p === 1)).toBe(true)
    expect(out[0].rows[1].probs.every((p) => p === 0)).toBe(true)
  })
})

describe('thresholdOdds cost handling', () => {
  it('ignores cards with no cost when marking the first cast turn', () => {
    const cards = [site('Spring River', { water: 1 }, 30), spell('Odd', null, { water: 1 }), spell('Real', 3, { water: 1 })]
    expect(buildThresholdOdds(cards)[0].rows[0].firstTurn).toBe(3)
  })
})
