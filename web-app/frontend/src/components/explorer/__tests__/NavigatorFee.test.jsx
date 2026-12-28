import { describe, it, expect, vi, beforeEach } from 'vitest'
import { render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'

vi.mock('@/api/explorerApplications', () => ({
  getMyFee: vi.fn(),
  payMyFee: vi.fn(),
}))

import { getMyFee, payMyFee } from '@/api/explorerApplications'
import NavigatorFee, { money } from '../NavigatorFee'

const due = {
  due: true, event_name: 'Waterloo Explorer', event_date: '2099-04-10', player_count: 14,
  per_player_cents: 1000, amount_cents: 14000, status: 'unpaid', can_pay: true,
}

describe('NavigatorFee', () => {
  beforeEach(() => vi.clearAllMocks())

  it('formats money', () => {
    expect(money(14000)).toBe('$140')
    expect(money(1050)).toBe('$10.50')
  })

  it('explains the fee before results are in', async () => {
    getMyFee.mockResolvedValue({ fee: { due: false } })
    render(<NavigatorFee applicationId={1} />)
    expect(await screen.findByText(/\$10 for every player/)).toBeInTheDocument()
    expect(screen.queryByRole('button')).not.toBeInTheDocument()
  })

  it('shows players x $10 and opens Stripe', async () => {
    getMyFee.mockResolvedValue({ fee: due })
    payMyFee.mockResolvedValue({ url: 'https://checkout.stripe.com/c/1' })
    const assign = vi.fn()
    Object.defineProperty(window, 'location', { value: { ...window.location, assign }, writable: true })
    render(<NavigatorFee applicationId={7} />)
    expect(await screen.findByText(/14 players × \$10 = \$140/)).toBeInTheDocument()
    await userEvent.click(screen.getByRole('button', { name: 'Pay $140' }))
    expect(payMyFee).toHaveBeenCalledWith(7)
    await waitFor(() => expect(assign).toHaveBeenCalledWith('https://checkout.stripe.com/c/1'))
  })

  it('passes the Stripe session back to the server on return', async () => {
    getMyFee.mockResolvedValue({ fee: { ...due, status: 'paid' } })
    render(<NavigatorFee applicationId={7} returnSessionId="cs_1" />)
    expect(await screen.findByText(/Paid, thank you/)).toBeInTheDocument()
    expect(getMyFee).toHaveBeenCalledWith(7, 'cs_1')
    expect(screen.queryByRole('button')).not.toBeInTheDocument()
  })

  it('says when online payment is not open', async () => {
    getMyFee.mockResolvedValue({ fee: { ...due, can_pay: false } })
    render(<NavigatorFee applicationId={7} />)
    expect(await screen.findByRole('button', { name: 'Pay $140' })).toBeDisabled()
    expect(screen.getByText(/Message an Explorer admin/)).toBeInTheDocument()
  })
})
