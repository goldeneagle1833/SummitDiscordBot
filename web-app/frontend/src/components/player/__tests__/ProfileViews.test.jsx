import { describe, it, expect } from 'vitest'
import { screen, renderWithRouter } from '@/test/test-utils'
import PlayerHeader, { ProfileViews } from '../PlayerHeader'

const base = {
  data: { name: 'Alice' },
  playerId: '1',
  eventFilter: 'lifetime',
  pastEvents: [],
  onEventChange: () => {},
  canSeeLifetime: true,
  onReport: () => {},
}

describe('Profile view count', () => {
  it('shows the total and this week to the owner', () => {
    renderWithRouter(<PlayerHeader {...base} views={{ total: 1234, last_7_days: 56, since: '2026-11-30' }} />)
    expect(screen.getByText('1,234')).toBeInTheDocument()
    expect(screen.getByText(/profile views/)).toBeInTheDocument()
    expect(screen.getByText('56')).toBeInTheDocument()
    expect(screen.getByText('Only you can see this.')).toBeInTheDocument()
  })

  it('reads "1 profile view" and leaves out the week at zero', () => {
    const one = renderWithRouter(<ProfileViews views={{ total: 1, last_7_days: 1 }} />)
    expect(one.container.textContent).toContain('1 profile view · 1 this week')
    one.unmount()
    const none = renderWithRouter(<ProfileViews views={{ total: 0, last_7_days: 0 }} />)
    expect(none.container.textContent).toContain('0 profile views')
    expect(none.container.textContent).not.toContain('this week')
  })

  it('shows nothing without counts (visitors)', () => {
    renderWithRouter(<PlayerHeader {...base} />)
    expect(screen.queryByText(/profile view/)).toBeNull()
  })
})
