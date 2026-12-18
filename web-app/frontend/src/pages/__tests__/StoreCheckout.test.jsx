import { describe, it, expect, vi, beforeEach } from 'vitest'
import { Routes, Route } from 'react-router-dom'
import { screen, renderWithRouter, userEvent } from '@/test/test-utils'

vi.mock('@/context/AuthContext', () => ({ useAuth: vi.fn() }))
vi.mock('@/api/store', async () => {
  const actual = await vi.importActual('@/api/store')
  return {
    ...actual,
    getProducts: vi.fn(),
    getCheckoutPrefill: vi.fn(),
    createCheckout: vi.fn(),
    previewTicketReset: vi.fn(),
  }
})

import { useAuth } from '@/context/AuthContext'
import { getProducts, getCheckoutPrefill, createCheckout, previewTicketReset } from '@/api/store'
import { CART_KEY, loadCart } from '@/hooks/useStoreCart'
import StoreCheckout from '../StoreCheckout'

const TOKEN = { id: 1, name: 'Fire Token', price_cents: 500, currency: 'USD', stock_quantity: 10 }
const RARE = { id: 2, name: 'Rare Token', price_cents: 1500, currency: 'USD', stock_quantity: 10 }

function renderCheckout() {
  return renderWithRouter(
    <Routes>
      <Route path="/store/checkout" element={<StoreCheckout />} />
      <Route path="/store" element={<div>store page</div>} />
      <Route path="/login" element={<div>login page</div>} />
    </Routes>,
    { route: '/store/checkout' },
  )
}

describe('StoreCheckout page', () => {
  beforeEach(() => {
    sessionStorage.clear()
    vi.clearAllMocks()
    useAuth.mockReturnValue({ user: { id: 'buyer', auth_provider: 'discord' }, loading: false })
    getProducts.mockResolvedValue({ products: [TOKEN, RARE] })
    getCheckoutPrefill.mockResolvedValue({ email: null, free_shipping: false })
    previewTicketReset.mockResolvedValue({ will_reset: false, entries: [] })
  })

  it('builds the order from the saved cart with current prices', async () => {
    sessionStorage.setItem(CART_KEY, JSON.stringify({ 1: 2 }))
    getProducts.mockResolvedValue({ products: [{ ...TOKEN, price_cents: 600 }, RARE] })
    renderCheckout()
    expect(await screen.findByText('Fire Token')).toBeInTheDocument()
    expect(screen.queryByText('Rare Token')).not.toBeInTheDocument()
    expect(screen.getAllByText('$12.00').length).toBeGreaterThan(0)
  })

  it('shows envelope shipping, then Ground Advantage past six cards', async () => {
    sessionStorage.setItem(CART_KEY, JSON.stringify({ 1: 3 }))
    getProducts.mockResolvedValue({ products: [{ ...TOKEN, ship_cards: 2 }, { ...RARE, ship_cards: 6 }] })
    const first = renderCheckout()
    expect(await screen.findByText(/Plain white envelope/)).toBeInTheDocument()
    expect(screen.getByText('$1.99')).toBeInTheDocument()
    expect(screen.getByText('$16.99')).toBeInTheDocument()
    first.unmount()

    sessionStorage.setItem(CART_KEY, JSON.stringify({ 1: 1, 2: 1 }))
    renderCheckout()
    expect(await screen.findByText('USPS Ground Advantage')).toBeInTheDocument()
    expect(screen.getByText('$5.99')).toBeInTheDocument()
  })

  it('leaves shipping to payment when a listing has no shipping set', async () => {
    sessionStorage.setItem(CART_KEY, JSON.stringify({ 1: 1, 2: 1 }))
    getProducts.mockResolvedValue({ products: [{ ...TOKEN, ship_cards: 2 }, RARE] })
    renderCheckout()
    expect(await screen.findByText('Shipping calculated at payment')).toBeInTheDocument()
  })

  it('survives a refresh because the cart comes from storage', async () => {
    sessionStorage.setItem(CART_KEY, JSON.stringify({ 2: 1 }))
    const first = renderCheckout()
    expect(await screen.findByText('Rare Token')).toBeInTheDocument()
    first.unmount()

    renderCheckout()
    expect(await screen.findByText('Rare Token')).toBeInTheDocument()
  })

  it('sends only product ids and quantities, and keeps the cart until payment', async () => {
    sessionStorage.setItem(CART_KEY, JSON.stringify({ 1: 2, 2: 1 }))
    createCheckout.mockReturnValue(new Promise(() => {})) // stay on "redirecting"
    getCheckoutPrefill.mockResolvedValue({ email: null, free_shipping: false, ship_state: 'OH' })
    renderCheckout()
    await userEvent.click(await screen.findByRole('button', { name: /Continue to payment/ }))

    expect(createCheckout).toHaveBeenCalledWith({
      items: [
        { product_id: 1, quantity: 2 },
        { product_id: 2, quantity: 1 },
      ],
      email: undefined,
      ship_state: 'OH',
    })
    expect(screen.getByText('Redirecting to Stripe...')).toBeInTheDocument()
    expect(loadCart()).toEqual({ 1: 2, 2: 1 })
  })

  it('asks for a continental US state before payment', async () => {
    sessionStorage.setItem(CART_KEY, JSON.stringify({ 1: 1 }))
    getProducts.mockResolvedValue({
      products: [TOKEN],
      ship_area: {
        label: 'Continental US',
        detail: 'We ship to the lower 48 states and DC only.',
        states: [{ code: 'OH', name: 'Ohio' }, { code: 'TX', name: 'Texas' }],
      },
    })
    renderCheckout()
    const picker = await screen.findByLabelText('State your order ships to')
    expect(screen.queryByRole('option', { name: 'Alaska' })).not.toBeInTheDocument()
    expect(screen.getByText(/lower 48 states and DC only/)).toBeInTheDocument()
    await userEvent.click(screen.getByRole('button', { name: /Continue to payment/ }))
    expect(screen.getByText('Pick the state your order ships to.')).toBeInTheDocument()
    expect(createCheckout).not.toHaveBeenCalled()
    await userEvent.selectOptions(picker, 'TX')
    createCheckout.mockReturnValue(new Promise(() => {}))
    await userEvent.click(screen.getByRole('button', { name: /Continue to payment/ }))
    expect(createCheckout).toHaveBeenCalledWith(expect.objectContaining({ ship_state: 'TX' }))
  })

  it('clamps the saved cart to current stock', async () => {
    sessionStorage.setItem(CART_KEY, JSON.stringify({ 1: 9 }))
    getProducts.mockResolvedValue({ products: [{ ...TOKEN, stock_quantity: 3 }] })
    renderCheckout()
    expect(await screen.findByText('3x')).toBeInTheDocument()
    expect(loadCart()).toEqual({ 1: 3 })
  })

  it('sends buyers with an empty cart back to the store', async () => {
    renderCheckout()
    expect(await screen.findByText('store page')).toBeInTheDocument()
  })

  it('waits for auth instead of bouncing to login', () => {
    useAuth.mockReturnValue({ user: null, loading: true })
    sessionStorage.setItem(CART_KEY, JSON.stringify({ 1: 1 }))
    renderCheckout()
    expect(screen.queryByText('login page')).not.toBeInTheDocument()
    expect(getProducts).not.toHaveBeenCalled()
  })

  it('sends signed-out visitors to login with the cart intact', () => {
    useAuth.mockReturnValue({ user: false, loading: false })
    sessionStorage.setItem(CART_KEY, JSON.stringify({ 1: 1 }))
    renderCheckout()
    expect(screen.getByText('login page')).toBeInTheDocument()
    expect(loadCart()).toEqual({ 1: 1 })
  })

  describe('late ticket warning', () => {
    const TICKET = { id: 3, name: 'Season 9 Ticket', price_cents: 1500, currency: 'USD', product_type: 'discord_role', stock_quantity: 50 }
    const WARNING = {
      will_reset: true, event_name: 'Gothic Season 9', cap: 1500,
      entries: [{ avatar: 'Imposter', from: 1612, to: 1500 }, { avatar: 'Battlemage', from: 1538, to: 1500 }],
    }

    beforeEach(() => {
      sessionStorage.setItem(CART_KEY, JSON.stringify({ 3: 1 }))
      getProducts.mockResolvedValue({ products: [TICKET] })
      createCheckout.mockReturnValue(new Promise(() => {}))
    })

    it('shows what will reset and only pays after "I understand"', async () => {
      previewTicketReset.mockResolvedValue(WARNING)
      renderCheckout()
      await userEvent.click(await screen.findByRole('button', { name: /Continue to payment/ }))

      expect(previewTicketReset).toHaveBeenCalledWith([3])
      const dialog = await screen.findByRole('dialog')
      expect(dialog).toHaveTextContent('Gothic Season 9')
      expect(dialog).toHaveTextContent('Imposter')
      expect(dialog).toHaveTextContent('1612')
      expect(createCheckout).not.toHaveBeenCalled()

      const go = screen.getByRole('button', { name: 'Continue anyway' })
      expect(go).toBeDisabled()
      await userEvent.click(screen.getByRole('checkbox'))
      await userEvent.click(go)
      expect(createCheckout).toHaveBeenCalledTimes(1)
    })

    it('cancel closes the warning without paying', async () => {
      previewTicketReset.mockResolvedValue(WARNING)
      renderCheckout()
      await userEvent.click(await screen.findByRole('button', { name: /Continue to payment/ }))
      await userEvent.click(await screen.findByRole('button', { name: 'Cancel' }))
      expect(screen.queryByRole('dialog')).not.toBeInTheDocument()
      expect(createCheckout).not.toHaveBeenCalled()
    })

    it('goes straight to payment when nothing would reset', async () => {
      renderCheckout()
      await userEvent.click(await screen.findByRole('button', { name: /Continue to payment/ }))
      expect(screen.queryByRole('dialog')).not.toBeInTheDocument()
      expect(createCheckout).toHaveBeenCalledTimes(1)
    })
  })
})
