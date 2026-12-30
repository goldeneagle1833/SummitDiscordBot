import { useState, useEffect } from 'react'
import { Link, useNavigate, useSearchParams } from 'react-router-dom'
import { useAuth } from '@/context/AuthContext'
import { getProducts, getStorefronts, formatMoney } from '@/api/store'
import { DEFAULT_SHIP_AREA, SHIP_AREA_HEADLINE } from '@/utils/storeShipArea'
import useStoreCart, {
  DEFAULT_STOREFRONT, cartCount, isCoachingProduct, loadCart, saveCart, isRoleOnly, isRoleProduct, maxQuantity, reconcileCart,
} from '@/hooks/useStoreCart'
import CoachingBookModal from '@/components/store/CoachingBookModal'
import Spinner from '@/components/ui/Spinner'
import FramedImage from '@/components/store/FramedImage'
import LinkifiedText from '@/components/ui/LinkifiedText'
import usePageTitle from '@/hooks/usePageTitle'
import ImageLightbox from '@/components/store/ImageLightbox'
import NewTag from '@/components/common/NewTag'
import { useIsNew } from '@/hooks/useNewContent'
import { ES_STOREFRONT_SLUG } from '@/utils/explorerSite'
import { sizedImage } from '../utils/sizedImage'
import useViewCount from '@/hooks/useViewCount'
import ShareLinkButton from '@/components/ui/ShareLinkButton'

export function LoginPromptModal({ onClose }) {
  const returnUrl = encodeURIComponent(window.location.href)

  useEffect(() => {
    const handler = (e) => { if (e.key === 'Escape') onClose() }
    window.addEventListener('keydown', handler)
    return () => window.removeEventListener('keydown', handler)
  }, [onClose])

  return (
    <div className="fixed inset-0 z-[1100] flex items-center justify-center bg-black/60" onClick={onClose}>
      <div className="bg-bg-surface border border-border rounded-lg w-full max-w-sm mx-4" onClick={(e) => e.stopPropagation()}>
        <div className="p-6 text-center">
          <h3 className="text-lg font-display text-secondary mb-2">Sign in to check out</h3>
          <p className="text-sm text-text-muted mb-5">
            Your cart is saved and will be waiting when you get back.
          </p>
          <div className="space-y-3 mb-4">
            <a
              href={`/auth/discord?next=${returnUrl}`}
              className="block w-full px-5 py-3 bg-[#5865F2] text-white rounded-lg font-medium hover:bg-[#4752C4] transition-colors"
            >
              Sign in with Discord
            </a>
            <a
              href={`/auth/google?next=${returnUrl}`}
              className="block w-full px-5 py-3 bg-bg-elevated border border-border rounded-lg font-medium hover:border-primary/50 transition-colors"
            >
              Sign in with Google
            </a>
          </div>
          <button
            onClick={onClose}
            className="text-sm text-text-muted hover:text-text transition-colors"
          >
            Keep browsing
          </button>
        </div>
      </div>
    </div>
  )
}

function productImages(p) {
  if (p.images?.length) return p.images
  return p.image_url ? [p.image_url] : []
}

// Main image plus a thumbnail strip when a product has more than one image.
// Clicking the main image opens it full screen, uncropped.
export function ProductGallery({ product }) {
  const images = productImages(product)
  const [index, setIndex] = useState(0)
  const [viewing, setViewing] = useState(false)
  const current = images[Math.min(index, images.length - 1)]

  if (images.length === 0) {
    return (
      <div className="w-full aspect-[3/2] bg-gradient-to-br from-bg-elevated to-bg-surface flex items-center justify-center">
        <svg width="48" height="48" viewBox="0 0 24 24" fill="none" className="text-border">
          <rect x="3" y="3" width="18" height="18" rx="2" stroke="currentColor" strokeWidth="1.5" />
          <circle cx="8.5" cy="8.5" r="1.5" fill="currentColor" />
          <path d="M21 15l-5-5L5 21" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round" strokeLinejoin="round" />
        </svg>
      </div>
    )
  }

  return (
    <div>
      <button
        type="button"
        onClick={() => setViewing(true)}
        aria-label={`View ${product.name} image full screen`}
        className="group relative block w-full cursor-zoom-in"
      >
        <FramedImage src={sizedImage(current, 800)} alt={product.name} framing={product.image_framing?.[current]} className="w-full aspect-[3/2]" />
        <span className="absolute bottom-2 right-2 h-8 w-8 flex items-center justify-center rounded-full bg-black/60 text-white/90 opacity-70 group-hover:opacity-100 group-hover:text-secondary transition" aria-hidden="true">
          <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
            <path d="M15 3h6v6M9 21H3v-6M21 3l-7 7M3 21l7-7" />
          </svg>
        </span>
      </button>
      {viewing && (
        <ImageLightbox
          images={images}
          startIndex={images.indexOf(current)}
          alt={product.name}
          onClose={() => setViewing(false)}
        />
      )}
      {images.length > 1 && (
        <div className="flex gap-1.5 p-2 overflow-x-auto bg-bg-elevated/60" role="list" aria-label={`${product.name} images`}>
          {images.map((url, i) => (
            <button
              key={url}
              type="button"
              role="listitem"
              onClick={() => setIndex(i)}
              aria-label={`Show image ${i + 1} of ${product.name}`}
              aria-current={i === index ? 'true' : undefined}
              className={`shrink-0 rounded border overflow-hidden transition-colors ${
                i === index ? 'border-secondary' : 'border-border hover:border-secondary/50'
              }`}
            >
              <img src={sizedImage(url, 200)} alt="" className="h-12 w-12 object-cover" />
            </button>
          ))}
        </div>
      )}
    </div>
  )
}

// Used when the storefront list can't load: everything shows in one tab
const FALLBACK_STOREFRONTS = [{ id: null, slug: DEFAULT_STOREFRONT, name: 'Summit Store' }]

// The Explorer Series storefront lives on the Explorer Series site's Shop
// instead of as a tab here.
const MINI_SITE_STOREFRONTS = [ES_STOREFRONT_SLUG]

/**
 * storefrontSlug: show just that storefront, with no tabs (the Explorer Series
 * site's Shop). Without it, /store shows every other storefront as tabs.
 */
const COACHING_TAB = 'coaching'

export default function Store({ storefrontSlug = null }) {
  usePageTitle(storefrontSlug ? 'Shop' : 'Store')
  const { user } = useAuth()
  const isNewProduct = useIsNew('store')
  const navigate = useNavigate()
  const [params, setParams] = useSearchParams()
  const [allProducts, setAllProducts] = useState([])
  const [allStorefronts, setStorefronts] = useState(FALLBACK_STOREFRONTS)
  // Invited sellers have no tab of their own: their listings show in the
  // Tokens tab beside Summit's, each seller checking out separately
  const sellerFronts = storefrontSlug ? [] : allStorefronts.filter((s) => s.seller_mode)
  const storefronts = storefrontSlug
    ? allStorefronts.filter((s) => s.slug === storefrontSlug)
    : allStorefronts.filter((s) => !MINI_SITE_STOREFRONTS.includes(s.slug) && !s.seller_mode)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState(null)
  const [showLoginPrompt, setShowLoginPrompt] = useState(false)
  const [booking, setBooking] = useState(null) // coaching product being booked
  const [bookCoachId, setBookCoachId] = useState(null) // coach picked from a profile link
  const [isCoach, setIsCoach] = useState(false)
  const [shipArea, setShipArea] = useState(DEFAULT_SHIP_AREA)

  // Summit's own storefront shows as two tabs: Tokens (things to buy) and Coaching
  const coachingTab = !storefrontSlug && params.get('storefront') === COACHING_TAB
  const sellerLink = sellerFronts.some((s) => s.slug === params.get('storefront'))
  const active =
    (coachingTab || sellerLink ? storefronts[0] : storefronts.find((s) => s.slug === params.get('storefront'))) ||
    storefronts[0] ||
    { id: -1, slug: storefrontSlug || DEFAULT_STOREFRONT, name: 'Shop', accepts_payments: false }
  // Each storefront has its own cart, because each one checks out separately
  const [cart, setCart] = useStoreCart(active.slug) // { [productId]: quantity }
  const products = allProducts.filter((p) =>
    active.id == null || p.storefront_id === active.id ||
    (p.storefront_id == null && active === storefronts[0]),
  )
  const isSummit = !storefrontSlug && active === storefronts[0]
  const tokensTab = isSummit && !coachingTab
  const sellerById = Object.fromEntries(sellerFronts.map((s) => [s.id, s]))
  const sellerProducts = tokensTab ? allProducts.filter((p) => sellerById[p.storefront_id]) : []
  // One cart per seller ({ slug: { productId: qty } }), saved like any storefront's
  const [sellerCarts, setSellerCarts] = useState({})
  const sellerSlugs = sellerFronts.map((s) => s.slug).join(',')
  useEffect(() => {
    setSellerCarts(Object.fromEntries(sellerFronts.map((s) => [s.slug, loadCart(s.slug)])))
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [sellerSlugs])
  const changeSellerCart = (slug, update) => setSellerCarts((all) => {
    const next = update(all[slug] || {})
    saveCart(next, slug)
    return { ...all, [slug]: next }
  })
  const hasCoaching = isSummit && products.some(isCoachingProduct)
  // What the grid shows: on Summit, coaching listings live on their own tab
  const shown = [
    ...(!isSummit || !hasCoaching ? products
      : products.filter((p) => (coachingTab ? isCoachingProduct(p) : !isCoachingProduct(p)))),
    ...sellerProducts.filter((p) => !isCoachingProduct(p)),
  ]
  const tabs = storefronts.flatMap((sf) => (
    sf === storefronts[0] && !storefrontSlug
      ? [{ key: sf.slug, label: 'Tokens', sf, params: {} },
         ...(allProducts.some((p) => isCoachingProduct(p) && (p.storefront_id == null || p.storefront_id === sf.id))
           ? [{ key: COACHING_TAB, label: 'Coaching', sf, params: { storefront: COACHING_TAB }, coaching: true }]
           : [])]
      : [{ key: sf.slug, label: sf.name, sf, params: { storefront: sf.slug } }]
  ))
  const activeTabKey = coachingTab && hasCoaching ? COACHING_TAB : active.slug
  const linkedCoachId = Number(params.get('coach')) || null
  // Shared item links (/store?item=<id>) open the item's tab and scroll to it
  const linkedItemId = Number(params.get('item')) || null

  // View counts (admin only): each store tab, the Coaching tab, and coaches' own booking links
  const showingCoaching = !loading && coachingTab && hasCoaching
  useViewCount('store', !loading && !error && !showingCoaching && active.id !== -1 ? active.slug : null)
  useViewCount('coaching', showingCoaching ? 'store_tab' : null)
  useViewCount('coaching', showingCoaching && linkedCoachId ? `coach-${linkedCoachId}` : null)

  useEffect(() => {
    Promise.all([
      getProducts(),
      getStorefronts().catch(() => null),
    ])
      .then(([data, sf]) => {
        setAllProducts(data.products || [])
        setIsCoach(Boolean(data.is_coach))
        if (data.ship_area) setShipArea(data.ship_area)
        if (sf?.storefronts?.length) setStorefronts(sf.storefronts)
      })
      .catch((err) => setError(err.message))
      .finally(() => setLoading(false))
  }, [])

  // Old links (/store?book=<listing>&coach=<coach>) now open the Coaching tab
  useEffect(() => {
    if (!params.get('book')) return
    const next = { storefront: COACHING_TAB }
    if (params.get('coach')) next.coach = params.get('coach')
    setParams(next, { replace: true })
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [])

  useEffect(() => {
    if (loading || !linkedItemId) return
    const item = allProducts.find((p) => p.id === linkedItemId)
    if (!item) return
    if (isCoachingProduct(item)) {
      if (!coachingTab) setParams({ storefront: COACHING_TAB }, { replace: true })
      return
    }
    const front = allStorefronts.find((s) => s.id === item.storefront_id)
    if (front && !front.seller_mode && front !== storefronts[0] && params.get('storefront') !== front.slug) {
      setParams({ storefront: front.slug, item: String(item.id) }, { replace: true })
      return
    }
    const el = document.getElementById(`store-item-${item.id}`)
    if (el) el.scrollIntoView({ behavior: 'smooth', block: 'center' })
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [loading, linkedItemId, allProducts, params])

  // A saved cart may reference sold-out, hidden, or over-limit items
  useEffect(() => {
    if (!loading) setCart((c) => reconcileCart(c, products))
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [loading, active.slug, allProducts])
  useEffect(() => {
    if (loading) return
    for (const sf of sellerFronts) {
      changeSellerCart(sf.slug, (c) => reconcileCart(c, allProducts.filter((p) => p.storefront_id === sf.id)))
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [loading, sellerSlugs, allProducts])

  const qtyOf = (p) => (sellerById[p.storefront_id] ? (sellerCarts[sellerById[p.storefront_id].slug] || {})[p.id] || 0 : cart[p.id] || 0)

  const setQty = (id, qty, max) => {
    const clamped = Math.max(0, Math.min(qty, max))
    const product = allProducts.find((p) => p.id === id)
    const seller = product && sellerById[product.storefront_id]
    const update = (c) => {
      const next = { ...c }
      if (clamped === 0) delete next[id]
      else next[id] = clamped
      return next
    }
    if (seller) {
      changeSellerCart(seller.slug, update)
      return
    }
    setCart((c) => {
      const next = { ...c }
      if (clamped === 0) delete next[id]
      else next[id] = clamped
      return next
    })
  }

  const cartItems = products.filter((p) => cart[p.id])
  const subtotal = cartItems.reduce((sum, p) => sum + p.price_cents * cart[p.id], 0)
  const totalQty = cartItems.reduce((n, p) => n + cart[p.id], 0)
  const cartIsDigital = cartItems.length > 0 && cartItems.every(isRoleOnly)
  const sellerCartBars = tokensTab ? sellerFronts.map((sf) => {
    const c = sellerCarts[sf.slug] || {}
    const items = sellerProducts.filter((p) => p.storefront_id === sf.id && c[p.id])
    return {
      sf, items,
      qty: items.reduce((n, p) => n + c[p.id], 0),
      subtotal: items.reduce((sum, p) => sum + p.price_cents * c[p.id], 0),
    }
  }).filter((b) => b.items.length) : []

  // Storefronts other than Summit can't check out until their Stripe is set up
  const notTakingOrders = active.accepts_payments === false
  const goToCheckout = () =>
    navigate(`/store/checkout?storefront=${encodeURIComponent(active.slug)}`)

  if (loading) return <Spinner className="py-20" />
  if (error) return <p className="text-center text-accent-red py-8">{error}</p>

  return (
    <div>
      <div className="flex flex-wrap items-start justify-between gap-3 mb-4">
        <h1 className="text-2xl font-display text-secondary">{storefrontSlug ? active.name : 'Summit Store'}</h1>
        <div className="flex flex-col items-end gap-2">
          {user && (
            <Link to="/store/orders" className="text-sm text-primary hover:underline">
              My orders
            </Link>
          )}
          {isCoach && (
            <Link to="/coaching" className="text-sm text-primary hover:underline">
              My coaching
            </Link>
          )}
        </div>
      </div>

      {storefrontSlug ? <div className="border-b border-border mb-6" /> : (
      <div role="tablist" aria-label="Storefronts" className="flex gap-6 border-b border-border mb-6 overflow-x-auto no-scrollbar">
        {tabs.map((tab) => {
          const { sf } = tab
          const selected = tab.key === activeTabKey
          const sellersInCart = !tab.coaching && sf === storefronts[0]
            ? sellerFronts.reduce((n, s) => n + Object.values(sellerCarts[s.slug] || {}).reduce((a, b) => a + b, 0), 0)
            : 0
          const inCart = (tab.coaching ? 0 : sf.slug === active.slug ? totalQty : cartCount(sf.slug)) + sellersInCart
          return (
            <button
              key={tab.key}
              type="button"
              role="tab"
              aria-selected={selected}
              onClick={() => setParams(tab.params)}
              className={`py-3 -mb-px border-b-2 text-sm font-semibold whitespace-nowrap transition-colors flex items-center gap-2 ${
                selected
                  ? 'border-secondary text-secondary'
                  : 'border-transparent text-text-muted hover:text-text'
              }`}
            >
              {tab.label}
              {inCart > 0 && (
                <span className="text-xs bg-bg-elevated text-text rounded-full px-2 py-0.5" aria-label={`${inCart} in cart`}>
                  {inCart}
                </span>
              )}
            </button>
          )
        })}
      </div>
      )}

      {coachingTab && hasCoaching ? (
        <p className="text-sm text-text-muted mb-5 max-w-3xl">
          Book one-on-one help from a Summit coach: deck reviews, replay breakdowns and live
          sessions. Pick your coach, then what you want from them. After you pay, Summit Bot opens
          a private Discord channel for you and your coach.
        </p>
      ) : (<>
      {active.description && (
        <p className="text-sm text-text-muted mb-2 max-w-3xl whitespace-pre-line">
          <LinkifiedText text={active.description} />
        </p>
      )}
      <div className="mb-5 max-w-3xl rounded-lg border border-secondary/50 bg-secondary/10 px-4 py-3">
        <p className="flex items-center gap-2 text-sm font-semibold text-secondary">
          <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true" className="shrink-0">
            <rect x="1" y="3" width="15" height="13" rx="2" />
            <polygon points="16 8 20 8 23 11 23 16 16 16 16 8" />
            <circle cx="5.5" cy="18.5" r="2.5" />
            <circle cx="18.5" cy="18.5" r="2.5" />
          </svg>
          {SHIP_AREA_HEADLINE}
        </p>
        <p className="mt-1 text-sm text-text-muted">{shipArea.detail}</p>
        {active.shipping_note && (
          <p className="mt-1.5 text-sm text-text-muted whitespace-pre-line">{active.shipping_note}</p>
        )}
      </div>

      </>)}

      {notTakingOrders && (
        <p className="text-sm bg-secondary/10 border border-secondary/30 rounded-lg px-4 py-3 mb-5 max-w-3xl">
          {active.name} isn't taking orders yet. You can still browse their products.
        </p>
      )}

      {coachingTab && hasCoaching ? (
        shown[0].needs_discord_login ? (
          <div className="max-w-3xl rounded-lg border border-border bg-bg-surface p-5">
            <p className="text-text-primary font-medium mb-1">Log in to book coaching</p>
            <p className="text-sm text-text-muted mb-3">
              Your coach talks to you in a private channel on the Summit Discord, so booking needs your Discord account.
            </p>
            <a
              href={`/auth/discord?next=${encodeURIComponent(window.location.pathname + window.location.search)}`}
              className="inline-flex items-center gap-1.5 rounded-lg bg-[#5865F2] hover:bg-[#4752c4] text-white text-sm font-semibold px-4 py-2 transition-colors"
            >
              Log in with Discord
            </a>
          </div>
        ) : (
          <CoachingBookModal key={`${shown[0].id}-${linkedCoachId}`} product={shown[0]} initialCoachId={linkedCoachId} inline />
        )
      ) : shown.length === 0 ? (
        <p className="text-center text-text-muted py-12">
          Nothing for sale right now. Check back soon!
        </p>
      ) : (
        <div className="grid gap-5 sm:grid-cols-2 lg:grid-cols-3">
          {shown.map((p) => {
            const qty = qtyOf(p)
            const seller = sellerById[p.storefront_id]
            const max = maxQuantity(p)
            const soldOut = p.stock_quantity === 0
            const limitReached = !soldOut && p.remaining_this_month === 0
            const isRole = isRoleProduct(p)
            const isCoaching = isCoachingProduct(p)
            const hasRole = isRole && p.has_role
            const lowStock = !soldOut && p.stock_quantity <= 5
            return (
              <div
                key={p.id}
                id={`store-item-${p.id}`}
                className={`bg-bg-surface border rounded-lg overflow-hidden flex flex-col transition-all duration-200 ${
                  p.id === linkedItemId ? 'ring-2 ring-secondary ' : ''
                }${
                  soldOut
                    ? 'border-border opacity-60'
                    : 'border-border hover:border-secondary/40 hover:-translate-y-0.5 hover:shadow-harsh'
                }`}
              >
                <ProductGallery product={p} />
                <div className="p-4 flex flex-col flex-1">
                  <div className="flex items-start justify-between gap-2">
                    <h2 className="font-semibold text-text-primary flex items-center gap-2">
                      {p.name}
                      {isNewProduct(p.created_at) && <NewTag />}
                    </h2>
                    <ShareLinkButton
                      path={`/store?item=${p.id}`}
                      nativeShare
                      shareTitle={p.name}
                      hint="Copy a link to this item"
                      className="shrink-0 text-xs text-text-muted hover:text-primary px-2 py-1 -mr-1 -mt-0.5"
                    />
                  </div>
                  {isRole && (
                    <p className="mt-1 flex items-center gap-1.5 text-xs font-medium text-[#8f99f7]">
                      <svg width="14" height="14" viewBox="0 0 24 24" fill="currentColor" aria-hidden="true">
                        <path d="M20.3 4.4A19.8 19.8 0 0 0 15.4 3l-.6 1.3a18.3 18.3 0 0 0-5.6 0L8.6 3a19.7 19.7 0 0 0-4.9 1.4C.6 9 0 13.6.3 18.1a19.9 19.9 0 0 0 6 3l1.3-2a12.9 12.9 0 0 1-2-1l.5-.4a14.2 14.2 0 0 0 12.2 0l.5.4c-.6.4-1.3.7-2 1l1.3 2a19.8 19.8 0 0 0 6-3c.5-5.2-.8-9.7-3.8-13.7ZM8.5 15.3c-1.2 0-2.2-1.1-2.2-2.4s1-2.4 2.2-2.4 2.2 1.1 2.2 2.4-1 2.4-2.2 2.4Zm7 0c-1.2 0-2.2-1.1-2.2-2.4s1-2.4 2.2-2.4 2.2 1.1 2.2 2.4-1 2.4-2.2 2.4Z" />
                      </svg>
                      {isRoleOnly(p)
                        ? 'Discord role · added to your account after payment, nothing shipped'
                        : 'Includes a Discord role · added after payment, the rest ships'}
                    </p>
                  )}
                  {isCoaching && (
                    <p className="mt-1 text-xs font-medium text-secondary">
                      Coaching · pick your options and coach, then chat in a private Discord channel
                    </p>
                  )}
                  {seller && (
                    <p className="mt-1 text-xs font-medium text-secondary">
                      Sold and shipped by {seller.name}
                    </p>
                  )}
                  {p.description && (
                    <p className="text-sm text-text-muted mt-1 flex-1">{p.description}</p>
                  )}
                  <div className="flex items-center justify-between mt-3">
                    <span className="text-secondary font-semibold text-lg">
                      {isCoaching && <span className="text-xs font-normal text-text-muted mr-1">From</span>}
                      {formatMoney(isCoaching ? (p.coaching_from_cents ?? p.price_cents) : p.price_cents, p.currency)}
                    </span>
                    {soldOut ? (
                      <span className="text-xs font-medium bg-accent-red/20 text-accent-red px-2.5 py-1 rounded-full">
                        Sold out
                      </span>
                    ) : (isRole || isCoaching) && p.needs_discord_login ? (
                      <a
                        href={`/auth/discord?next=${encodeURIComponent(window.location.pathname + window.location.search)}`}
                        className="inline-flex items-center gap-1.5 rounded-lg bg-[#5865F2] hover:bg-[#4752c4] text-white text-sm font-semibold px-3 py-2 transition-colors"
                      >
                        <svg width="16" height="16" viewBox="0 0 24 24" fill="currentColor" aria-hidden="true">
                          <path d="M20.3 4.4A19.8 19.8 0 0 0 15.4 3l-.6 1.3a18.3 18.3 0 0 0-5.6 0L8.6 3a19.7 19.7 0 0 0-4.9 1.4C.6 9 0 13.6.3 18.1a19.9 19.9 0 0 0 6 3l1.3-2a12.9 12.9 0 0 1-2-1l.5-.4a14.2 14.2 0 0 0 12.2 0l.5.4c-.6.4-1.3.7-2 1l1.3 2a19.8 19.8 0 0 0 6-3c.5-5.2-.8-9.7-3.8-13.7ZM8.5 15.3c-1.2 0-2.2-1.1-2.2-2.4s1-2.4 2.2-2.4 2.2 1.1 2.2 2.4-1 2.4-2.2 2.4Zm7 0c-1.2 0-2.2-1.1-2.2-2.4s1-2.4 2.2-2.4 2.2 1.1 2.2 2.4-1 2.4-2.2 2.4Z" />
                        </svg>
                        Log in with Discord
                      </a>
                    ) : isCoaching ? (
                      <button
                        type="button"
                        onClick={() => setBooking(p)}
                        className="bg-primary hover:bg-primary-dark text-white text-sm font-semibold px-4 py-2 rounded-lg transition-colors"
                      >
                        Book coaching
                      </button>
                    ) : hasRole ? (
                      <span className="text-xs font-medium bg-[#5865F2]/20 text-[#8f99f7] px-2.5 py-1 rounded-full">
                        You have this role
                      </span>
                    ) : limitReached ? (
                      <span className="text-xs font-medium bg-bg-elevated text-text-muted px-2.5 py-1 rounded-full">
                        Monthly limit reached
                      </span>
                    ) : (
                      <div className="flex items-center rounded-lg border border-border overflow-hidden">
                        <button
                          onClick={() => setQty(p.id, qty - 1, max)}
                          disabled={qty === 0}
                          className="w-9 h-9 flex items-center justify-center bg-bg-elevated hover:bg-bg-raised text-text-muted hover:text-text transition-colors disabled:opacity-30 disabled:hover:bg-bg-elevated"
                          aria-label={`Remove one ${p.name}`}
                        >
                          <svg width="14" height="14" viewBox="0 0 14 14"><path d="M3 7h8" stroke="currentColor" strokeWidth="2" strokeLinecap="round" /></svg>
                        </button>
                        <span className="w-9 h-9 flex items-center justify-center text-sm font-medium bg-bg-surface border-x border-border">
                          {qty}
                        </span>
                        <button
                          onClick={() => setQty(p.id, qty + 1, max)}
                          disabled={qty >= max}
                          className="w-9 h-9 flex items-center justify-center bg-bg-elevated hover:bg-bg-raised text-text-muted hover:text-text transition-colors disabled:opacity-30 disabled:hover:bg-bg-elevated"
                          aria-label={`Add one ${p.name}`}
                        >
                          <svg width="14" height="14" viewBox="0 0 14 14"><path d="M7 3v8M3 7h8" stroke="currentColor" strokeWidth="2" strokeLinecap="round" /></svg>
                        </button>
                      </div>
                    )}
                  </div>
                  {p.max_per_user_monthly != null && (
                    <p className="text-xs text-text-muted mt-2">
                      Limit {p.max_per_user_monthly} per month
                      {p.remaining_this_month != null && !limitReached &&
                        p.remaining_this_month < p.max_per_user_monthly &&
                        ` · ${p.remaining_this_month} left for you`}
                    </p>
                  )}
                  {lowStock && (
                    <p className="text-xs text-yellow-500 font-medium mt-2">
                      Only {p.stock_quantity} left
                    </p>
                  )}
                </div>
              </div>
            )
          })}
        </div>
      )}

      {/* Carts stack at the bottom: each seller's, then Summit's */}
      <div className="sticky bottom-4 mt-8 space-y-2">
      {sellerCartBars.length > 0 && (
        <div className="space-y-2">
          {sellerCartBars.map(({ sf, items, qty, subtotal: sub }) => (
            <div key={sf.slug} className="bg-bg-elevated border border-secondary/30 rounded-lg p-4 shadow-harsh flex items-center justify-between gap-3">
              <div className="text-sm">
                <span className="block text-xs text-text-muted mb-0.5">{sf.name} cart · checks out and ships separately</span>
                <span className="font-medium text-text-primary">{qty} {qty === 1 ? 'item' : 'items'}</span>
                {' '}&middot;{' '}
                <span className="text-secondary font-semibold">{formatMoney(sub)}</span>
                <span className="text-text-muted ml-1.5 hidden sm:inline">+ shipping at checkout</span>
                <span className="sr-only">{items.map((p) => p.name).join(', ')}</span>
              </div>
              {user ? (
                <button
                  onClick={() => navigate(`/store/checkout?storefront=${encodeURIComponent(sf.slug)}`)}
                  className="bg-primary hover:bg-primary-dark text-white font-medium px-5 py-2.5 rounded-lg transition-colors whitespace-nowrap"
                >
                  Check out {sf.name}
                </button>
              ) : (
                <button onClick={() => setShowLoginPrompt(true)} className="bg-primary hover:bg-primary-dark text-white font-medium px-5 py-2.5 rounded-lg transition-colors">
                  Log in to check out
                </button>
              )}
            </div>
          ))}
        </div>
      )}

      {cartItems.length > 0 && !(coachingTab && hasCoaching) && (
        <div className="bg-bg-elevated border border-secondary/30 rounded-lg p-4 flex items-center justify-between shadow-harsh">
          <div className="text-sm">
            {(storefronts.length > 1 || sellerCartBars.length > 0) && (
              <span className="block text-xs text-text-muted mb-0.5">{active.name} cart</span>
            )}
            <span className="font-medium text-text-primary">
              {totalQty} {totalQty === 1 ? 'item' : 'items'}
            </span>
            {' '}&middot;{' '}
            <span className="text-secondary font-semibold">{formatMoney(subtotal)}</span>
            {!cartIsDigital && (
              <span className="text-text-muted ml-1.5 hidden sm:inline">+ shipping at checkout</span>
            )}
          </div>
          {notTakingOrders ? (
            <button
              disabled
              className="bg-primary text-white font-medium px-5 py-2.5 rounded-lg opacity-50"
            >
              Not taking orders yet
            </button>
          ) : user ? (
            <button
              onClick={goToCheckout}
              className="bg-primary hover:bg-primary-dark text-white font-medium px-5 py-2.5 rounded-lg transition-colors flex items-center gap-2"
            >
              Checkout
              <svg width="16" height="16" viewBox="0 0 16 16" fill="none"><path d="M6 3l5 5-5 5" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" /></svg>
            </button>
          ) : (
            <button
              onClick={() => setShowLoginPrompt(true)}
              className="bg-primary hover:bg-primary-dark text-white font-medium px-5 py-2.5 rounded-lg transition-colors"
            >
              Log in to check out
            </button>
          )}
        </div>
      )}

      </div>

      {showLoginPrompt && <LoginPromptModal onClose={() => setShowLoginPrompt(false)} />}
      {booking && (
        <CoachingBookModal
          product={booking}
          initialCoachId={bookCoachId}
          onClose={() => { setBooking(null); setBookCoachId(null) }}
        />
      )}
    </div>
  )
}
