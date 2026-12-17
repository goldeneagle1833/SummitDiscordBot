import { describe, it, expect, vi, beforeEach } from 'vitest'
import { screen, renderWithRouter, userEvent } from '@/test/test-utils'

vi.mock('@/api/coaching', () => ({ getCoachingListing: vi.fn() }))
vi.mock('@/api/store', async () => {
  const actual = await vi.importActual('@/api/store')
  return { ...actual, createCheckout: vi.fn() }
})

import { getCoachingListing } from '@/api/coaching'
import { createCheckout } from '@/api/store'
import CoachingBookModal from '../CoachingBookModal'

const LISTING = {
  product: { id: 5, name: 'Coaching', description: '', base_price_cents: 0 },
  options: [
    { id: 1, name: 'Deck review', description: '', price_cents: 1500 },
    { id: 2, name: 'Live coaching', description: '1 hour', price_cents: 4000 },
  ],
  coaches: [
    { id: 10, display_name: 'Ana', bio: 'Top 8 regular', option_ids: null, picture: null },
    { id: 11, display_name: 'Bo', bio: '', option_ids: [1], picture: null },
  ],
}

describe('CoachingBookModal', () => {
  beforeEach(() => {
    getCoachingListing.mockResolvedValue(LISTING)
    createCheckout.mockResolvedValue({ checkout_url: 'https://checkout.stripe.test' })
    Object.defineProperty(window, 'location', { configurable: true, writable: true, value: { ...window.location, assign: vi.fn() } })
  })

  it('prices the picked options and books the picked coach', async () => {
    const user = userEvent.setup()
    renderWithRouter(<CoachingBookModal product={{ id: 5, name: 'Coaching' }} onClose={() => {}} />)
    await user.click(await screen.findByText('Deck review'))
    await user.click(screen.getByText('Live coaching'))
    expect(screen.getByText('$55.00')).toBeInTheDocument()
    // Bo doesn't offer live coaching
    expect(screen.getByRole('radio', { name: /Bo/ })).toBeDisabled()
    await user.click(screen.getByRole('radio', { name: /Ana/ }))
    await user.type(screen.getByLabelText('What do you want help with'), 'My Geomancer list')
    await user.click(screen.getByRole('button', { name: 'Continue to payment' }))
    expect(createCheckout).toHaveBeenCalledWith({
      items: [{ product_id: 5, quantity: 1, option_ids: [1, 2], coach_id: 10, note: 'My Geomancer list' }],
    })
  })

  it('waits for an option and a coach', async () => {
    renderWithRouter(<CoachingBookModal product={{ id: 5, name: 'Coaching' }} onClose={() => {}} />)
    expect(await screen.findByRole('button', { name: 'Pick an option' })).toBeDisabled()
  })
})
