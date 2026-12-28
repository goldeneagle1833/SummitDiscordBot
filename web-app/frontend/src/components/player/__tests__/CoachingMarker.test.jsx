import { describe, it, expect, vi } from 'vitest'
import { screen, renderWithRouter } from '@/test/test-utils'

vi.mock('@/api/coaching', async () => {
  const actual = await vi.importActual('@/api/coaching')
  return { ...actual, getCoachCard: vi.fn() }
})

import { getCoachCard } from '@/api/coaching'
import CoachingMarker from '../CoachingMarker'

describe('CoachingMarker', () => {
  it('links visitors to the booking window with the coach picked', async () => {
    getCoachCard.mockResolvedValue({ coach: { id: 7, display_name: 'Ana' }, product_id: 3 })
    renderWithRouter(<CoachingMarker playerId="555" />)
    expect(await screen.findByText('Coaching services available')).toBeInTheDocument()
    expect(screen.getByRole('link', { name: 'Book coaching' })).toHaveAttribute('href', '/store?storefront=coaching&coach=7')
  })

  it('shows nothing for players who are not coaching', async () => {
    getCoachCard.mockResolvedValue({ coach: null })
    renderWithRouter(<CoachingMarker playerId="1" />)
    await Promise.resolve()
    expect(screen.queryByText('Coaching services available')).not.toBeInTheDocument()
  })
})
