import { describe, it, expect, vi, beforeEach } from 'vitest'
import { Routes, Route } from 'react-router-dom'
import { screen, renderWithRouter, userEvent, waitFor, within } from '@/test/test-utils'

vi.mock('@/context/AuthContext', () => ({ useAuth: vi.fn() }))
vi.mock('@/api/coaching', async () => {
  const actual = await vi.importActual('@/api/coaching')
  return {
    ...actual,
    getCoachingListing: vi.fn().mockResolvedValue({
      product: { id: 30, name: 'Summit Coaching', description: '', base_price_cents: 0 },
      options: [{ id: 1, name: 'Deck review', description: '', price_cents: 1500 }],
      coaches: [{ id: 7, user_id: '5', display_name: 'Coach Ana', bio: '', offers: [1], state: 'open' }],
    }),
  }
})
vi.mock('@/api/views', () => ({ recordView: vi.fn().mockResolvedValue({ views: 3 }) }))
vi.mock('@/api/store', async () => {
  const actual = await vi.importActual('@/api/store')
  return { ...actual, getProducts: vi.fn(), getStorefronts: vi.fn() }
})

import { useAuth } from '@/context/AuthContext'
import { recordView } from '@/api/views'
import { getProducts, getStorefronts } from '@/api/store'
import { CART_KEY, loadCart, cartKey } from '@/hooks/useStoreCart'
import Store from '../Store'

const TOKEN = { id: 1, name: 'Fire Token', price_cents: 500, currency: 'USD', stock_quantity: 10, max_per_user_monthly: null }
const CAPPED = { id: 2, name: 'Rare Token', price_cents: 1500, currency: 'USD', stock_quantity: 10, max_per_user_monthly: 3 }

function CheckoutStub() {
  return <div>checkout page{window.location.search}</div>
}

function renderStore(route = '/store') {
  return renderWithRouter(
    <Routes>
      <Route path="/store" element={<Store />} />
      <Route path="/store/checkout" element={<CheckoutStub />} />
    </Routes>,
    { route },
  )
}

describe('Store page', () => {
  beforeEach(() => {
    sessionStorage.clear()
    getProducts.mockReset()
    getStorefronts.mockReset()
    getStorefronts.mockResolvedValue({ storefronts: [] })
    useAuth.mockReturnValue({ user: false, loading: false })
  })

  it('gives every item a Share link and highlights a shared item', async () => {
    window.HTMLElement.prototype.scrollIntoView = vi.fn()
    getProducts.mockResolvedValue({ products: [TOKEN, CAPPED] })
    renderStore('/store?item=2')
    await screen.findByText('Rare Token')
    expect(screen.getAllByRole('button', { name: /Share/ })).toHaveLength(2)
    expect(document.getElementById('store-item-2').className).toContain('ring-2')
    expect(document.getElementById('store-item-1').className).not.toContain('ring-2')
    await waitFor(() => expect(window.HTMLElement.prototype.scrollIntoView).toHaveBeenCalled())
  })

  it('sells a Discord role one per order, with no shipping', async () => {
    useAuth.mockReturnValue({ user: { id: '1', auth_provider: 'discord' }, loading: false })
    getProducts.mockResolvedValue({
      products: [{ ...TOKEN, id: 9, name: 'Season 9 Ticket', product_type: 'discord_role', has_role: false }],
    })
    renderStore()
    expect(await screen.findByText(/Discord role · added to your account after payment/)).toBeInTheDocument()
    await userEvent.click(screen.getByLabelText('Add one Season 9 Ticket'))
    expect(screen.getByLabelText('Add one Season 9 Ticket')).toBeDisabled()
    expect(screen.queryByText('+ shipping at checkout')).not.toBeInTheDocument()
  })

  it('sells a bundle that ships and gives a role', async () => {
    useAuth.mockReturnValue({ user: { id: '1', auth_provider: 'discord' }, loading: false })
    getProducts.mockResolvedValue({
      products: [{ ...TOKEN, id: 10, name: 'Ticket Bundle', product_type: 'bundle', has_role: false }],
    })
    renderStore()
    expect(await screen.findByText(/Includes a Discord role/)).toBeInTheDocument()
    await userEvent.click(screen.getByLabelText('Add one Ticket Bundle'))
    expect(screen.getByLabelText('Add one Ticket Bundle')).toBeDisabled()
    expect(screen.getByText('+ shipping at checkout')).toBeInTheDocument()
  })

  it('tells people who already hold the role', async () => {
    useAuth.mockReturnValue({ user: { id: '1', auth_provider: 'discord' }, loading: false })
    getProducts.mockResolvedValue({
      products: [{ ...TOKEN, id: 9, name: 'Season 9 Ticket', product_type: 'discord_role', has_role: true }],
    })
    renderStore()
    expect(await screen.findByText('You have this role')).toBeInTheDocument()
    expect(screen.queryByLabelText('Add one Season 9 Ticket')).not.toBeInTheDocument()
  })

  it('shows a Discord role to logged-out visitors with a login button instead of the cart', async () => {
    useAuth.mockReturnValue({ user: null, loading: false })
    getProducts.mockResolvedValue({
      products: [{ ...TOKEN, id: 9, name: 'Season 9 Ticket', product_type: 'discord_role', needs_discord_login: true }],
    })
    renderStore()
    const login = await screen.findByRole('link', { name: /Log in with Discord/ })
    expect(login.getAttribute('href')).toMatch(/^\/auth\/discord\?next=/)
    expect(screen.queryByLabelText('Add one Season 9 Ticket')).not.toBeInTheDocument()
  })

  it('shows a thumbnail strip for products with several images and switches the main image', async () => {
    getProducts.mockResolvedValue({
      products: [{ ...TOKEN, images: ['/one.png', '/two.png', '/three.png'] }],
    })
    renderStore()
    const main = await screen.findByAltText('Fire Token')
    expect(main).toHaveAttribute('src', '/one.png')

    await userEvent.click(screen.getByLabelText('Show image 2 of Fire Token'))
    expect(screen.getByAltText('Fire Token')).toHaveAttribute('src', '/two.png')
  })

  it('opens the clicked image full screen and steps through the others', async () => {
    getProducts.mockResolvedValue({
      products: [{ ...TOKEN, images: ['/one.png', '/two.png', '/three.png'] }],
    })
    renderStore()
    await userEvent.click(await screen.findByLabelText('Show image 2 of Fire Token'))
    await userEvent.click(screen.getByLabelText('View Fire Token image full screen'))

    const viewer = screen.getByRole('dialog', { name: 'Fire Token image viewer' })
    expect(within(viewer).getByAltText('Fire Token')).toHaveAttribute('src', '/two.png')
    expect(viewer).toHaveTextContent('2 / 3')

    await userEvent.click(within(viewer).getByLabelText('Next image'))
    expect(within(viewer).getByAltText('Fire Token')).toHaveAttribute('src', '/three.png')
    await userEvent.keyboard('{ArrowRight}')
    expect(within(viewer).getByAltText('Fire Token')).toHaveAttribute('src', '/one.png')
    await userEvent.click(within(viewer).getByLabelText('Previous image'))
    expect(within(viewer).getByAltText('Fire Token')).toHaveAttribute('src', '/three.png')

    // Clicking the image itself keeps the viewer open
    await userEvent.click(within(viewer).getByAltText('Fire Token'))
    expect(screen.getByRole('dialog')).toBeInTheDocument()

    await userEvent.keyboard('{Escape}')
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument()
  })

  it('closes the full screen image with the X or a click outside it', async () => {
    getProducts.mockResolvedValue({ products: [{ ...TOKEN, image_url: '/solo.png', images: ['/solo.png'] }] })
    renderStore()
    await userEvent.click(await screen.findByLabelText('View Fire Token image full screen'))
    expect(screen.queryByLabelText('Next image')).not.toBeInTheDocument()
    await userEvent.click(screen.getByLabelText('Close image viewer'))
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument()

    await userEvent.click(screen.getByLabelText('View Fire Token image full screen'))
    await userEvent.click(screen.getByRole('dialog'))
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument()
  })

  it('shows a single image without a thumbnail strip', async () => {
    getProducts.mockResolvedValue({ products: [{ ...TOKEN, image_url: '/solo.png', images: ['/solo.png'] }] })
    renderStore()
    expect(await screen.findByAltText('Fire Token')).toHaveAttribute('src', '/solo.png')
    expect(screen.queryByLabelText('Fire Token images')).not.toBeInTheDocument()
  })

  it('does not pop the sign-in prompt when a guest arrives', async () => {
    getProducts.mockResolvedValue({ products: [TOKEN] })
    renderStore()
    expect(await screen.findByText('Fire Token')).toBeInTheDocument()
    expect(screen.queryByText('Sign in to check out')).not.toBeInTheDocument()
  })

  it('shows the sign-in prompt when a guest tries to check out', async () => {
    getProducts.mockResolvedValue({ products: [TOKEN] })
    renderStore()
    await userEvent.click(await screen.findByLabelText('Add one Fire Token'))
    await userEvent.click(screen.getByRole('button', { name: 'Log in to check out' }))
    expect(screen.getByText('Sign in to check out')).toBeInTheDocument()
    expect(screen.getByText(/Your cart is saved/)).toBeInTheDocument()

    await userEvent.click(screen.getByRole('button', { name: 'Keep browsing' }))
    expect(screen.queryByText('Sign in to check out')).not.toBeInTheDocument()
  })

  it('saves the cart as items are added', async () => {
    getProducts.mockResolvedValue({ products: [TOKEN] })
    renderStore()
    const add = await screen.findByLabelText('Add one Fire Token')
    await userEvent.click(add)
    await userEvent.click(add)
    expect(loadCart()).toEqual({ 1: 2 })
  })

  it('restores a saved cart (e.g. after signing in)', async () => {
    sessionStorage.setItem(CART_KEY, JSON.stringify({ 1: 2 }))
    getProducts.mockResolvedValue({ products: [TOKEN] })
    renderStore()
    expect(await screen.findByText('2 items')).toBeInTheDocument()
    expect(screen.getByText('$10.00')).toBeInTheDocument()
  })

  it('drops sold-out items and clamps quantities in a saved cart', async () => {
    sessionStorage.setItem(CART_KEY, JSON.stringify({ 1: 5, 2: 3 }))
    getProducts.mockResolvedValue({
      products: [
        { ...TOKEN, stock_quantity: 2 },
        { ...CAPPED, stock_quantity: 0 },
      ],
    })
    renderStore()
    expect(await screen.findByText('2 items')).toBeInTheDocument()
    await waitFor(() => expect(loadCart()).toEqual({ 1: 2 }))
  })

  it('caps the quantity at the buyer’s remaining monthly allowance', async () => {
    useAuth.mockReturnValue({ user: { id: 'buyer' }, loading: false })
    getProducts.mockResolvedValue({ products: [{ ...CAPPED, remaining_this_month: 1 }] })
    renderStore()
    expect(await screen.findByText(/Limit 3 per month/)).toHaveTextContent('1 left for you')
    const add = screen.getByLabelText('Add one Rare Token')
    await userEvent.click(add)
    expect(add).toBeDisabled()
  })

  it('shows the limit without a remaining count for guests', async () => {
    getProducts.mockResolvedValue({ products: [CAPPED] })
    renderStore()
    const note = await screen.findByText(/Limit 3 per month/)
    expect(note).not.toHaveTextContent('left for you')
  })

  it('replaces the quantity picker once the monthly limit is used up', async () => {
    useAuth.mockReturnValue({ user: { id: 'buyer' }, loading: false })
    getProducts.mockResolvedValue({ products: [{ ...CAPPED, remaining_this_month: 0 }] })
    renderStore()
    expect(await screen.findByText('Monthly limit reached')).toBeInTheDocument()
    expect(screen.queryByLabelText('Add one Rare Token')).not.toBeInTheDocument()
  })

  it('goes to checkout for a signed-in buyer', async () => {
    useAuth.mockReturnValue({ user: { id: 'buyer' }, loading: false })
    getProducts.mockResolvedValue({ products: [TOKEN] })
    renderStore()
    await userEvent.click(await screen.findByLabelText('Add one Fire Token'))
    await userEvent.click(screen.getByRole('button', { name: /Checkout/ }))
    expect(screen.getByText('checkout page')).toBeInTheDocument()
  })
})

describe('Store storefront tabs', () => {
  const SUMMIT = { id: 1, slug: 'summit', name: 'Summit Store', description: '' }
  const EXPLORER = { id: 2, slug: 'explorer', name: 'Explorer Store', description: 'Explorer series gear' }
  const MAT = { id: 9, name: 'Explorer Mat', price_cents: 2000, currency: 'USD', stock_quantity: 5, max_per_user_monthly: null, storefront_id: 2 }

  beforeEach(() => {
    sessionStorage.clear()
    getProducts.mockReset()
    getStorefronts.mockReset()
    useAuth.mockReturnValue({ user: { id: 'buyer' }, loading: false })
    getStorefronts.mockResolvedValue({ storefronts: [SUMMIT, EXPLORER] })
    getProducts.mockResolvedValue({ products: [{ ...TOKEN, storefront_id: 1 }, MAT] })
  })

  it('titles the page and no longer offers storefront applications', async () => {
    renderStore()
    expect(await screen.findByRole('heading', { name: 'Summit Store' })).toBeInTheDocument()
    expect(screen.queryByRole('link', { name: 'Apply to have a storefront' })).not.toBeInTheDocument()
  })

  it('no longer shows the Crit Apparel shirts card', async () => {
    renderStore()
    expect(await screen.findByText('Fire Token')).toBeInTheDocument()
    expect(screen.queryByRole('link', { name: /Summit T-Shirts/ })).not.toBeInTheDocument()
    expect(screen.queryByText(/Crit Apparel/)).not.toBeInTheDocument()
  })

  it('says nothing is for sale when the Summit Store is empty', async () => {
    getProducts.mockResolvedValue({ products: [MAT] })
    renderStore()
    expect(await screen.findByText(/Nothing for sale/)).toBeInTheDocument()
  })

  it('shows one storefront at a time', async () => {
    renderStore()
    expect(await screen.findByText('Fire Token')).toBeInTheDocument()
    expect(screen.queryByText('Explorer Mat')).not.toBeInTheDocument()

    await userEvent.click(screen.getByRole('tab', { name: /Explorer Store/ }))
    expect(screen.getByText('Explorer Mat')).toBeInTheDocument()
    expect(screen.getByText('Explorer series gear')).toBeInTheDocument()
    expect(screen.queryByText('Fire Token')).not.toBeInTheDocument()
  })

  it("won't check out a storefront that isn't taking orders yet", async () => {
    getStorefronts.mockResolvedValue({ storefronts: [SUMMIT, { ...EXPLORER, accepts_payments: false }] })
    renderStore('/store?storefront=explorer')
    expect(await screen.findByText(/Explorer Store isn't taking orders yet/)).toBeInTheDocument()
    await userEvent.click(screen.getByLabelText('Add one Explorer Mat'))
    expect(screen.getByRole('button', { name: 'Not taking orders yet' })).toBeDisabled()
    expect(screen.queryByRole('button', { name: /^Checkout/ })).not.toBeInTheDocument()
  })

  it('has no Explorer Apparel tab, and old apparel links open the Summit Store', async () => {
    renderStore('/store?tab=explorer-apparel')
    expect(await screen.findByText('Fire Token')).toBeInTheDocument()
    expect(screen.getByRole('tab', { name: /Tokens/ })).toHaveAttribute('aria-selected', 'true')
    expect(screen.queryByRole('tab', { name: /Apparel/ })).not.toBeInTheDocument()
  })

  it('splits the Summit Store into Tokens and Coaching tabs', async () => {
    const COACHING = { id: 30, name: 'Summit Coaching', price_cents: 0, coaching_from_cents: 1500, currency: 'USD',
      stock_quantity: 100, max_per_user_monthly: null, storefront_id: 1, product_type: 'coaching' }
    getProducts.mockResolvedValue({ products: [{ ...TOKEN, storefront_id: 1 }, COACHING, MAT] })
    renderStore()
    expect(await screen.findByText('Fire Token')).toBeInTheDocument()
    expect(screen.queryByText('Summit Coaching')).not.toBeInTheDocument()
    expect(screen.getByRole('tab', { name: /Tokens/ })).toHaveAttribute('aria-selected', 'true')
    await userEvent.click(screen.getByRole('tab', { name: 'Coaching' }))
    // The booking steps sit right on the tab: no listing card, no pop-up
    expect(await screen.findByRole('radio', { name: /Coach Ana/ })).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Book coaching' })).not.toBeInTheDocument()
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument()
    expect(screen.queryByText('Fire Token')).not.toBeInTheDocument()
    expect(screen.queryByText(/US shipping only/)).not.toBeInTheDocument()
  })

  it('opens the Coaching tab with the coach from a profile link picked', async () => {
    const COACHING = { id: 30, name: 'Summit Coaching', price_cents: 0, currency: 'USD',
      stock_quantity: 100, max_per_user_monthly: null, storefront_id: 1, product_type: 'coaching' }
    getProducts.mockResolvedValue({ products: [{ ...TOKEN, storefront_id: 1 }, COACHING] })
    renderStore('/store?book=30&coach=7')
    expect(await screen.findByRole('radio', { name: /Coach Ana/ })).toHaveAttribute('aria-checked', 'true')
    expect(screen.getByRole('tab', { name: 'Coaching' })).toHaveAttribute('aria-selected', 'true')
  })

  it('counts views of each tab and of coach links, without showing them', async () => {
    const COACHING = { id: 30, name: 'Summit Coaching', price_cents: 0, currency: 'USD',
      stock_quantity: 100, max_per_user_monthly: null, storefront_id: 1, product_type: 'coaching' }
    getProducts.mockResolvedValue({ products: [{ ...TOKEN, storefront_id: 1 }, COACHING] })
    recordView.mockClear()
    renderStore('/store?storefront=coaching&coach=7')
    await screen.findByRole('radio', { name: /Coach Ana/ })
    await waitFor(() => expect(recordView).toHaveBeenCalledWith('coaching', 'coach-7'))
    expect(recordView).toHaveBeenCalledWith('coaching', 'store_tab')
    expect(recordView).not.toHaveBeenCalledWith('store', expect.anything())
    await userEvent.click(screen.getByRole('tab', { name: /Tokens/ }))
    await waitFor(() => expect(recordView).toHaveBeenCalledWith('store', 'summit'))
    expect(screen.queryByText(/3 views/)).not.toBeInTheDocument()
  })

  it('shows no Coaching tab when nothing is for sale there', async () => {
    renderStore()
    expect(await screen.findByText('Fire Token')).toBeInTheDocument()
    expect(screen.queryByRole('tab', { name: 'Coaching' })).not.toBeInTheDocument()
  })

  it('highlights US shipping only on every storefront, with its own note', async () => {
    getStorefronts.mockResolvedValue({
      storefronts: [SUMMIT, { ...EXPLORER, shipping_note: 'LIMITED RUN PRE-ORDER' }],
    })
    renderStore()
    expect(await screen.findByText(/US shipping only/)).toBeInTheDocument()
    expect(screen.queryByText('LIMITED RUN PRE-ORDER')).not.toBeInTheDocument()
    await userEvent.click(screen.getByRole('tab', { name: /Explorer Store/ }))
    expect(screen.getByText(/US shipping only/)).toBeInTheDocument()
    expect(screen.getByText('LIMITED RUN PRE-ORDER')).toBeInTheDocument()
  })

  it('opens the tab named in the link', async () => {
    renderStore('/store?storefront=explorer')
    expect(await screen.findByText('Explorer Mat')).toBeInTheDocument()
  })

  it('keeps a separate cart per storefront', async () => {
    renderStore()
    await userEvent.click(await screen.findByLabelText('Add one Fire Token'))
    await userEvent.click(screen.getByRole('tab', { name: /Explorer Store/ }))
    await userEvent.click(screen.getByLabelText('Add one Explorer Mat'))
    await userEvent.click(screen.getByLabelText('Add one Explorer Mat'))

    expect(loadCart('summit')).toEqual({ 1: 1 })
    expect(loadCart('explorer')).toEqual({ 9: 2 })
    expect(sessionStorage.getItem(cartKey('explorer'))).not.toBeNull()
    expect(screen.getByText('Explorer Store cart')).toBeInTheDocument()
    // The other storefront's tab shows what's waiting in its cart
    expect(screen.getByLabelText('1 in cart')).toBeInTheDocument()
  })

  it('checks out only the open storefront', async () => {
    renderStore('/store?storefront=explorer')
    await userEvent.click(await screen.findByLabelText('Add one Explorer Mat'))
    await userEvent.click(screen.getByRole('button', { name: /Checkout/ }))
    expect(screen.getByText(/checkout page/)).toBeInTheDocument()
  })
})

describe('Invited sellers in the Tokens tab', () => {
  const SUMMIT = { id: 1, slug: 'summit', name: 'Summit Store', description: '' }
  const POSEY = { id: 7, slug: 'posey-tokens', name: 'Posey Tokens', description: '', seller_mode: 1, accepts_payments: true }
  const HORNS = { id: 21, name: 'Horns Token', price_cents: 600, currency: 'USD', stock_quantity: 5, max_per_user_monthly: null, storefront_id: 7 }

  beforeEach(() => {
    sessionStorage.clear()
    getProducts.mockReset()
    getStorefronts.mockReset()
    useAuth.mockReturnValue({ user: { id: 'buyer' }, loading: false })
    getStorefronts.mockResolvedValue({ storefronts: [SUMMIT, POSEY] })
    getProducts.mockResolvedValue({ products: [{ ...TOKEN, storefront_id: 1 }, HORNS] })
  })

  it('shows seller listings beside Summit tokens, with no seller tab', async () => {
    renderStore()
    expect(await screen.findByText('Horns Token')).toBeInTheDocument()
    expect(screen.getByText('Fire Token')).toBeInTheDocument()
    expect(screen.getByText('Sold and shipped by Posey Tokens')).toBeInTheDocument()
    expect(screen.queryByRole('tab', { name: /Posey Tokens/ })).not.toBeInTheDocument()
  })

  it("puts a seller's items in their own cart and checks them out separately", async () => {
    renderStore()
    await userEvent.click(await screen.findByLabelText('Add one Fire Token'))
    await userEvent.click(screen.getByLabelText('Add one Horns Token'))
    expect(loadCart('summit')).toEqual({ 1: 1 })
    expect(loadCart('posey-tokens')).toEqual({ 21: 1 })
    expect(screen.getByLabelText('2 in cart')).toBeInTheDocument()
    await userEvent.click(screen.getByRole('button', { name: 'Check out Posey Tokens' }))
    expect(screen.getByText(/checkout page/)).toBeInTheDocument()
  })

  it('opens the Tokens tab from a seller link (checkout cancel)', async () => {
    renderStore('/store?storefront=posey-tokens')
    expect(await screen.findByText('Horns Token')).toBeInTheDocument()
    expect(screen.getByRole('tab', { name: /Tokens/ })).toHaveAttribute('aria-selected', 'true')
  })
})

describe('Explorer Series storefront', () => {
  const SUMMIT = { id: 1, slug: 'summit', name: 'Summit Store', accepts_payments: true }
  const EXPLORER = { id: 2, slug: 'explorer-series', name: 'Explorer Series Art Prints', accepts_payments: true }
  const PRINT = { ...TOKEN, id: 9, name: 'Compass Print', storefront_id: 2 }
  const SUMMIT_TOKEN = { ...TOKEN, storefront_id: 1 }

  beforeEach(() => {
    sessionStorage.clear()
    useAuth.mockReturnValue({ user: false, loading: false })
    getStorefronts.mockResolvedValue({ storefronts: [SUMMIT, EXPLORER] })
    getProducts.mockResolvedValue({ products: [SUMMIT_TOKEN, PRINT] })
  })

  it('is not a tab on /store any more', async () => {
    renderStore()
    await screen.findByText('Fire Token')
    expect(screen.queryByRole('tab', { name: /Explorer Series/ })).toBeNull()
    expect(screen.queryByText('Compass Print')).toBeNull()
  })

  it('shows on its own, with no tabs, in the Explorer Series shop', async () => {
    renderWithRouter(
      <Routes>
        <Route path="/explorer-series/shop" element={<Store storefrontSlug="explorer-series" />} />
      </Routes>,
      { route: '/explorer-series/shop' },
    )
    await screen.findByText('Compass Print')
    expect(screen.getByRole('heading', { name: 'Explorer Series Art Prints' })).toBeInTheDocument()
    expect(screen.queryByRole('tablist')).toBeNull()
    expect(screen.queryByText('Fire Token')).toBeNull()
  })
})
