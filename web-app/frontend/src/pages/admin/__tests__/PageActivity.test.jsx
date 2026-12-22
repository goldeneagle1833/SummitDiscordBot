import { describe, it, expect, vi, beforeEach } from 'vitest'
import userEvent from '@testing-library/user-event'
import { screen, renderWithRouter } from '@/test/test-utils'

vi.mock('@/api/pageActivity', () => ({ getPageActivity: vi.fn(), getPageActivityDetail: vi.fn() }))

import { getPageActivity, getPageActivityDetail } from '@/api/pageActivity'
import PageActivity, { duration } from '../PageActivity'

const DETAIL = {
  page: '/store', visits: 10, avg_seconds: 75, median_seconds: 42, avg_scroll: 63, left_site_pct: 30,
  time_buckets: [{ label: 'Under 10 s', visits: 2 }, { label: '10-30 s', visits: 3 }, { label: '30 s-1 min', visits: 5 }],
  next_pages: [{ page: '/store?storefront=coaching', visits: 4 }, { page: '(left the site)', visits: 3 }],
  top_clicked: [{ label: 'Coaching', clicks: 6 }],
  total_clicks: 6, doc_h: 1500, points: [[10, 200]],
}

describe('PageActivity', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    getPageActivity.mockResolvedValue({ days: 7, pages: [
      { page: '/store', visits: 10, avg_seconds: 75, avg_scroll: 63, left_site_pct: 30, clicks: 6 },
      { page: '/cards', visits: 4, avg_seconds: 20, avg_scroll: 40, left_site_pct: 50, clicks: 1 },
    ] })
    getPageActivityDetail.mockResolvedValue(DETAIL)
  })

  it('lists pages and shows time, exits, next pages and clicks for the top one', async () => {
    renderWithRouter(<PageActivity />)
    expect(await screen.findByText('42s')).toBeInTheDocument()
    expect(screen.getByText('Left the site here')).toBeInTheDocument()
    expect(screen.getByText('/store?storefront=coaching')).toBeInTheDocument()
    expect(await screen.findByText('Coaching')).toBeInTheDocument()
    expect(screen.getByTitle('/store as visitors see it')).toHaveAttribute('src', '/store')
    expect(getPageActivityDetail).toHaveBeenCalledWith('/store', 7, '')
    expect(getPageActivityDetail).toHaveBeenCalledWith('/store', 7, 'desktop')
  })

  it('opens another page and switches the heat map to phone', async () => {
    renderWithRouter(<PageActivity />)
    await userEvent.click(await screen.findByRole('button', { name: '/cards' }))
    expect(getPageActivityDetail).toHaveBeenCalledWith('/cards', 7, '')
    await screen.findByText('Click heat map')
    await userEvent.click(screen.getByRole('group', { name: 'Heat map screen size' }).querySelector('button:nth-child(3)'))
    expect(getPageActivityDetail).toHaveBeenLastCalledWith('/cards', 7, 'phone')
  })

  it('formats durations', () => {
    expect(duration(5)).toBe('5s')
    expect(duration(75)).toBe('1m 15s')
    expect(duration(3725)).toBe('1h 2m')
  })
})
