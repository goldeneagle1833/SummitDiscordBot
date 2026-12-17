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
    { id: 3, name: "Bo's replay breakdown", description: '', price_cents: 2500, coach_id: 11 },
  ],
  coaches: [
    { id: 10, user_id: '555', display_name: 'Ana', bio: 'Top 8 regular', option_ids: null, offers: [1, 2], picture: null },
    { id: 11, display_name: 'Bo', bio: '', option_ids: [1], offers: [1, 3], picture: null },
  ],
}

describe('CoachingBookModal', () => {
  beforeEach(() => {
    getCoachingListing.mockResolvedValue(LISTING)
    createCheckout.mockResolvedValue({ checkout_url: 'https://checkout.stripe.test' })
    Object.defineProperty(window, 'location', { configurable: true, writable: true, value: { ...window.location, assign: vi.fn() } })
  })

  it('shows the coach first, then only that coach\'s services', async () => {
    const user = userEvent.setup()
    renderWithRouter(<CoachingBookModal product={{ id: 5, name: 'Coaching' }} onClose={() => {}} />)
    expect(await screen.findByText('Pick a coach to see what they offer.')).toBeInTheDocument()
    expect(screen.queryByText('Deck review')).not.toBeInTheDocument()
    await user.click(screen.getByRole('radio', { name: /Bo/ }))
    expect(screen.getByText("Bo's replay breakdown")).toBeInTheDocument()
    expect(screen.queryByText('Live coaching')).not.toBeInTheDocument()
    await user.click(screen.getByText('Deck review'))
    await user.click(screen.getByText("Bo's replay breakdown"))
    expect(screen.getByText('$40.00')).toBeInTheDocument()
    // Switching to Ana keeps Deck review, drops Bo's own service
    await user.click(screen.getByRole('radio', { name: /Ana/ }))
    expect(screen.queryByText("Bo's replay breakdown")).not.toBeInTheDocument()
    expect(screen.getAllByText('$15.00')).toHaveLength(2) // the service + the total
  })

  it('prices the picked services and books the picked coach', async () => {
    const user = userEvent.setup()
    renderWithRouter(<CoachingBookModal product={{ id: 5, name: 'Coaching' }} onClose={() => {}} />)
    await user.click(await screen.findByRole('radio', { name: /Ana/ }))
    await user.click(screen.getByText('Deck review'))
    await user.click(screen.getByText('Live coaching'))
    expect(screen.getByText('$55.00')).toBeInTheDocument()
    await user.type(screen.getByLabelText('What do you want help with'), 'My Geomancer list')
    await user.click(screen.getByRole('button', { name: 'Continue to payment' }))
    expect(createCheckout).toHaveBeenCalledWith({
      items: [{ product_id: 5, quantity: 1, option_ids: [1, 2], coach_id: 10, note: 'My Geomancer list' }],
    })
  })

  it('waits for a coach and a service', async () => {
    const user = userEvent.setup()
    renderWithRouter(<CoachingBookModal product={{ id: 5, name: 'Coaching' }} onClose={() => {}} />)
    expect(await screen.findByRole('button', { name: 'Pick a coach' })).toBeDisabled()
    await user.click(screen.getByRole('radio', { name: /Ana/ }))
    expect(screen.getByRole('button', { name: 'Pick a service' })).toBeDisabled()
  })

  it('starts with the coach from a profile link and links to coach profiles', async () => {
    renderWithRouter(<CoachingBookModal product={{ id: 5, name: 'Coaching' }} initialCoachId={11} onClose={() => {}} />)
    expect(await screen.findByText("Bo's replay breakdown")).toBeInTheDocument()
    expect(screen.getByRole('radio', { name: /Bo/ })).toHaveAttribute('aria-checked', 'true')
    expect(screen.getByRole('link', { name: "View Ana's Summit profile" })).toHaveAttribute('href', '/player/555')
  })
})
