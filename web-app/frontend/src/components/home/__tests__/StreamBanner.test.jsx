import { describe, it, expect, vi, afterEach } from 'vitest'
import { render, screen, waitFor } from '@testing-library/react'

vi.mock('@/api/cards', () => ({
  getAvatarImageFiles: vi.fn(() => Promise.resolve(['art-druid-bt-s-r.png', 'pathfinder.png'])),
}))

import StreamBanner from '../StreamBanner'
import { countdownParts, streamDateText, streamPhase } from '@/utils/featuredStream'

const STREAM = {
  kicker: "Sorcerer's Summit",
  title: 'Season 8 Finals',
  start: '2027-01-03T14:00:00-05:00',
  liveHours: 4,
  format: 'Best of 3',
  url: 'https://youtube.com/live/Mi_pGFsfhHY',
  left: { name: 'Yellow Knight', avatar: 'Pathfinder', blurb: 'Artist.' },
  right: { name: 'Sirmurrmurr', avatar: 'Druid', blurb: 'Brewer.' },
}
const START = new Date(STREAM.start).getTime()

afterEach(() => vi.useRealTimers())

describe('featuredStream helpers', () => {
  it('works out the phase around the start time', () => {
    expect(streamPhase(STREAM, START - 1000)).toBe('upcoming')
    expect(streamPhase(STREAM, START + 1000)).toBe('live')
    expect(streamPhase(STREAM, START + 4 * 3600 * 1000 + 1)).toBe('over')
    expect(streamPhase(null)).toBe('over')
  })

  it('counts down days, hours, minutes and seconds', () => {
    const left = (2 * 86400 + 3 * 3600 + 4 * 60 + 5) * 1000
    expect(countdownParts(STREAM.start, START - left)).toEqual({ days: 2, hours: 3, mins: 4, secs: 5 })
    expect(countdownParts(STREAM.start, START + 5000)).toEqual({ days: 0, hours: 0, mins: 0, secs: 0 })
  })

  it('shows the date in Eastern time', () => {
    expect(streamDateText(STREAM.start)).toBe('Sunday, January 3 · 2:00 PM EST')
  })
})

describe('StreamBanner', () => {
  it('shows the matchup, countdown and reminder link before the stream', async () => {
    vi.useFakeTimers({ toFake: ['Date'] })
    vi.setSystemTime(START - 86400 * 1000)
    render(<StreamBanner stream={STREAM} />)
    expect(screen.getByText('Season 8 Finals')).toBeInTheDocument()
    expect(screen.getByText('Yellow Knight')).toBeInTheDocument()
    expect(screen.getByText('Sirmurrmurr')).toBeInTheDocument()
    expect(screen.getByLabelText(/1 days 0 hours 0 minutes/)).toBeInTheDocument()
    const link = screen.getByRole('link', { name: /Get a reminder on YouTube/ })
    expect(link).toHaveAttribute('href', STREAM.url)
    await waitFor(() =>
      expect(screen.getByTestId('stream-art-right').style.backgroundImage).toContain('art-druid-bt-s-r.png'))
    expect(screen.getByTestId('stream-art-left').style.backgroundImage).toContain('pathfinder.png')
  })

  it('switches to LIVE during the stream', () => {
    vi.useFakeTimers({ toFake: ['Date'] })
    vi.setSystemTime(START + 60 * 1000)
    render(<StreamBanner stream={STREAM} />)
    expect(screen.getByText(/Live now/)).toBeInTheDocument()
    expect(screen.getByRole('link', { name: /Watch live on YouTube/ })).toBeInTheDocument()
  })

  it('hides itself after the stream', () => {
    vi.useFakeTimers({ toFake: ['Date'] })
    vi.setSystemTime(START + 5 * 3600 * 1000)
    render(<StreamBanner stream={STREAM} />)
    expect(screen.queryByTestId('stream-banner')).not.toBeInTheDocument()
  })
})
