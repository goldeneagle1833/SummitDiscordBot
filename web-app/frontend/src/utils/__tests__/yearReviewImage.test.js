import { afterEach, describe, expect, it, vi } from 'vitest'
import { shareFacts, shareFile } from '../yearReviewImage'

const review = {
  year: 2026,
  avatars: [{ name: 'Sparkmage', games: 120, win_rate: 55.5 }],
  streaks: { best_win: 9 },
  peak_rating: { rating: 1812, avatar: 'Sparkmage' },
  calendar: { busiest_month: { month: 11, games: 60 } },
  opponents: { unique: 44 },
  cards: { top: [{ name: 'Secret Card' }], pet: { name: 'Pudge Butcher', my_rate: 26.8, times_more: 8.6 } },
}

describe('shareFacts', () => {
  it('picks up to four headline facts', () => {
    const facts = shareFacts(review)
    expect(facts.map((f) => f.label)).toEqual([
      'Most played Avatar', 'Pet card', 'Longest win streak', 'Peak Avatar rating',
    ])
    expect(facts[1]).toEqual({ label: 'Pet card', value: 'Pudge Butcher', sub: '8.6x more than others' })
  })

  it('shows the busiest month when there is no pet card', () => {
    const facts = shareFacts({ ...review, cards: null })
    expect(facts[3]).toMatchObject({ label: 'Busiest month', value: 'November' })
  })

  it('puts no card but the pet card on the share image', () => {
    expect(JSON.stringify(shareFacts(review))).not.toContain('Secret Card')
  })

  it('skips facts the player does not have', () => {
    expect(shareFacts({ year: 2026, opponents: { unique: 3 } })).toEqual([
      { label: 'Different opponents', value: '3' },
    ])
  })
})

describe('shareFile', () => {
  const file = new File(['x'], 'a.png', { type: 'image/png' })
  const setNav = (props) => {
    for (const [k, v] of Object.entries(props)) Object.defineProperty(navigator, k, { value: v, configurable: true })
  }
  afterEach(() => setNav({ share: undefined, canShare: undefined }))

  it('says unsupported when the browser cannot share files', async () => {
    setNav({ share: undefined, canShare: undefined })
    expect(await shareFile(file)).toBe('unsupported')
  })

  it('opens the share sheet straight away', async () => {
    const share = vi.fn().mockResolvedValue()
    setNav({ share, canShare: () => true })
    expect(await shareFile(file)).toBe('shared')
    expect(share).toHaveBeenCalledWith({ files: [file], title: 'My Year in Review' })
  })

  it('falls back to the preview when the phone blocks the share', async () => {
    setNav({ share: vi.fn().mockRejectedValue(Object.assign(new Error('no'), { name: 'NotAllowedError' })), canShare: () => true })
    expect(await shareFile(file)).toBe('unsupported')
  })

  it('treats closing the share sheet as cancelled', async () => {
    setNav({ share: vi.fn().mockRejectedValue(Object.assign(new Error('x'), { name: 'AbortError' })), canShare: () => true })
    expect(await shareFile(file)).toBe('cancelled')
  })
})
