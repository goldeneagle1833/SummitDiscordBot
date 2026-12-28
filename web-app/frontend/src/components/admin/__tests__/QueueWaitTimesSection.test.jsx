import { describe, it, expect, vi } from 'vitest'
import { screen, waitFor, fireEvent } from '@testing-library/react'
import { renderWithRouter } from '@/test/test-utils'
import QueueWaitTimesSection, { formatWait } from '../QueueWaitTimesSection'
import { get } from '@/api/client'

vi.mock('@/api/client', () => ({ get: vi.fn(), post: vi.fn(), put: vi.fn(), patch: vi.fn(), del: vi.fn() }))

const hours = Array.from({ length: 24 }, (_, hour) => ({
  hour,
  matched: hour === 20 ? 40 : 0,
  gave_up: hour === 20 ? 3 : 0,
  median_seconds: hour === 20 ? 12 : null,
  p90_seconds: hour === 20 ? 150 : null,
  instant: hour === 20 ? 20 : 0,
  waited_median_seconds: hour === 20 ? 12 : null,
}))

const stats = {
  waits: 50, players: 20, matched: 45, left: 3, expired: 2,
  median_seconds: 8, p90_seconds: 170, avg_seconds: 52.4, longest_seconds: 1500,
  within_minute: 36, gave_up_median_seconds: 240, instant: 27, waited_median_seconds: 44,
}

const body = {
  success: true,
  days: 30,
  queue: null,
  logging_since: '2026-12-07T15:00:00-05:00',
  ...stats,
  queues: [
    { queue_type: 'ranked', label: 'Ranked', ...stats, matched: 40 },
    { queue_type: 'testing', label: 'Casual', ...stats, matched: 5, waited_median_seconds: 95 },
  ],
  by_hour: hours,
  by_day: [{ date: '2026-12-07', matched: 45, gave_up: 5, median_seconds: 8, p90_seconds: 170, instant: 30, waited_median_seconds: 20 }],
}

describe('formatWait', () => {
  it('reads like a clock', () => {
    expect(formatWait(null)).toBe('–')
    expect(formatWait(0)).toBe('0s')
    expect(formatWait(75)).toBe('1m 15s')
    expect(formatWait(120)).toBe('2m')
    expect(formatWait(3900)).toBe('1h 5m')
  })
})

describe('QueueWaitTimesSection', () => {
  it('shows the wait tiles, each queue, the busiest hour and days', async () => {
    get.mockResolvedValue(body)
    renderWithRouter(<QueueWaitTimesSection />)
    await waitFor(() => expect(screen.getByText('Median wait when nobody was waiting')).toBeInTheDocument())
    expect(screen.getByText('90% found a game within')).toBeInTheDocument()
    expect(screen.getByText('80%')).toBeInTheDocument() // 36 of 45 within a minute
    expect(screen.getByText('60%')).toBeInTheDocument() // 27 of 45 instant
    expect(screen.getAllByText('Ranked').length).toBeGreaterThan(0)
    expect(screen.getAllByText('1m 35s').length).toBeGreaterThan(0) // Casual median
    expect(screen.getByText(/40 found a game, 50% instantly, median 12s/)).toBeInTheDocument()
    expect(screen.getByText('By day')).toBeInTheDocument()
  })

  it('asks for one queue and the time range', async () => {
    get.mockResolvedValue(body)
    renderWithRouter(<QueueWaitTimesSection />)
    await waitFor(() => expect(get).toHaveBeenCalledWith(expect.stringMatching(/^\/api\/admin\/queue-wait-times\?days=30&tz=-?\d+$/)))
    fireEvent.click(await screen.findByRole('button', { name: 'Casual' }))
    await waitFor(() => expect(get).toHaveBeenCalledWith(expect.stringContaining('&queue=testing')))
    fireEvent.click(screen.getByRole('button', { name: 'All time' }))
    await waitFor(() => expect(get).toHaveBeenCalledWith(expect.stringContaining('days=0')))
  })

  it('says when nothing is logged yet', async () => {
    get.mockResolvedValue({ ...body, waits: 0, matched: 0, logging_since: null, queues: [], by_day: [] })
    renderWithRouter(<QueueWaitTimesSection />)
    await waitFor(() => expect(screen.getByText('No finished queue waits in this range yet.')).toBeInTheDocument())
    expect(screen.getByText(/Counting starts once the bot update is live/)).toBeInTheDocument()
  })
})
