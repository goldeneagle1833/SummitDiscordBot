import { describe, it, expect, vi, beforeEach } from 'vitest'
import userEvent from '@testing-library/user-event'
import { screen, renderWithRouter } from '@/test/test-utils'

vi.mock('@/api/coaching', async () => {
  const actual = await vi.importActual('@/api/coaching')
  return { ...actual, adminGetCoachingStats: vi.fn() }
})

import { adminGetCoachingStats } from '@/api/coaching'
import CoachingStats, { turnaroundText } from '../CoachingStats'

const STATS = {
  days: 30,
  totals: {
    bookings: 4, sales_cents: 12000, coach_cents: 7800, avg_order_cents: 3000, buyers: 3,
    repeat_buyers: 1, open: 1, done: 3, refunded: 1, avg_turnaround_hours: 60,
    on_time: 2, on_time_known: 3, avg_rating: 4.67, ratings: 3,
  },
  coaches: [{
    coach_id: 1, name: 'Coach Ana', bookings: 4, sales_cents: 12000, open: 1, done: 3,
    refunded: 1, avg_turnaround_hours: 60, avg_rating: 4.67, ratings: 3, repeat_buyers: 1, link_views: 7,
  }],
  services: [{ name: 'Deck review', bookings: 3, sales_cents: 4500 }],
  by_month: [{ month: '2026-11', bookings: 1, sales_cents: 3000 }, { month: '2026-12', bookings: 3, sales_cents: 9000 }],
  views: { store_tab: 40, apply: 12, coach_links: 7, since: '2026-12-22' },
}

describe('CoachingStats', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    adminGetCoachingStats.mockResolvedValue(STATS)
  })

  it('shows totals, coaches, services and views', async () => {
    renderWithRouter(<CoachingStats />)
    expect(await screen.findByText('Coach Ana')).toBeInTheDocument()
    expect(screen.getByText('1 open · 3 done')).toBeInTheDocument()
    expect(screen.getByText('4.7 ★')).toBeInTheDocument()
    expect(screen.getByText('2.5 days')).toBeInTheDocument()
    expect(screen.getByText('2 of 3 on time')).toBeInTheDocument()
    expect(screen.getByText('bookings per view: 10%')).toBeInTheDocument()
    expect(screen.getByText('7 coach link views')).toBeInTheDocument()
    expect(screen.getByText('Deck review')).toBeInTheDocument()
    expect(screen.getByText('Dec 2026')).toBeInTheDocument()
    expect(adminGetCoachingStats).toHaveBeenCalledWith(30)
  })

  it('switches the time range', async () => {
    renderWithRouter(<CoachingStats />)
    await screen.findByText('Coach Ana')
    await userEvent.click(screen.getByRole('button', { name: 'All time' }))
    expect(adminGetCoachingStats).toHaveBeenLastCalledWith(0)
  })

  it('formats turnaround', () => {
    expect(turnaroundText(null)).toBe('–')
    expect(turnaroundText(5.4)).toBe('5 h')
    expect(turnaroundText(72)).toBe('3.0 days')
  })
})
