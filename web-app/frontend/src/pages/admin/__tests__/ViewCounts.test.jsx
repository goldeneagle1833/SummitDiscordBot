import { describe, it, expect, vi, beforeEach } from 'vitest'
import { screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { renderWithRouter } from '@/test/test-utils'

vi.mock('@/api/client', () => ({ get: vi.fn(), post: vi.fn() }))
import { get, post } from '@/api/client'
import ViewCounts from '../ViewCounts'

const DATA = {
  success: true,
  days: 7,
  top: [{ kind: 'card', id: 'Pudge Butcher', name: 'Pudge Butcher', url: '/card/Pudge%20Butcher', views: 9 }],
  kinds: [
    { kind: 'profile', label: 'Profiles', views: 0, visitors: 0, pages: 0, since: null, rows: [] },
    { kind: 'card', label: 'Cards', views: 9, visitors: 5, pages: 1, since: '2026-12-03',
      rows: [{ kind: 'card', id: 'Pudge Butcher', name: 'Pudge Butcher', url: '/card/x', views: 9 }] },
  ],
}

describe('ViewCounts', () => {
  beforeEach(() => {
    get.mockReset().mockResolvedValue(DATA)
    post.mockReset()
  })

  it('lists the most viewed pages', async () => {
    renderWithRouter(<ViewCounts />)
    expect(await screen.findByText('Pudge Butcher')).toBeInTheDocument()
    expect(screen.getByText('Card views')).toBeInTheDocument()
  })

  it('previews past views, then adds them and reloads', async () => {
    post
      .mockResolvedValueOnce({ success: true, written: false, kinds: { profile: { views: 120, pages: 30, from: '2026-10-01', to: '2026-11-29' } } })
      .mockResolvedValueOnce({ success: true, written: true, kinds: { profile: { views: 120, pages: 30, from: '2026-10-01', to: '2026-11-29' } } })
    renderWithRouter(<ViewCounts />)
    await userEvent.click(await screen.findByRole('button', { name: 'Check past views' }))
    expect(post).toHaveBeenLastCalledWith('/api/admin/view-counts/backfill', { write: false })
    await userEvent.click(await screen.findByRole('button', { name: 'Add 120 past views' }))
    expect(post).toHaveBeenLastCalledWith('/api/admin/view-counts/backfill', { write: true })
    expect(await screen.findByText(/Added\./)).toBeInTheDocument()
    await waitFor(() => expect(get).toHaveBeenCalledTimes(2))
  })
})
