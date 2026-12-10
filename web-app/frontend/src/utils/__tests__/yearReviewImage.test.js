import { describe, expect, it } from 'vitest'
import { shareFacts } from '../yearReviewImage'

const review = {
  year: 2026,
  avatars: [{ name: 'Sparkmage', games: 120, win_rate: 55.5 }],
  streaks: { best_win: 9 },
  peak_rating: { rating: 1812, avatar: 'Sparkmage' },
  calendar: { busiest_month: { month: 11, games: 60 } },
  opponents: { unique: 44 },
  cards: { top: [{ name: 'Secret Card' }] },
}

describe('shareFacts', () => {
  it('picks up to four headline facts', () => {
    const facts = shareFacts(review)
    expect(facts.map((f) => f.label)).toEqual([
      'Most played Avatar', 'Longest win streak', 'Peak Avatar rating', 'Busiest month',
    ])
    expect(facts[3].value).toBe('November')
  })

  it('never puts cards on the share image', () => {
    expect(JSON.stringify(shareFacts(review))).not.toContain('Secret Card')
  })

  it('skips facts the player does not have', () => {
    expect(shareFacts({ year: 2026, opponents: { unique: 3 } })).toEqual([
      { label: 'Different opponents', value: '3' },
    ])
  })
})
