import { useCallback, useEffect, useState } from 'react'
import { useSearchParams } from 'react-router-dom'
import {
  getSellerInvite, acceptSellerInvite, getMySellerStores, startSellerPayoutSetup,
  refreshSellerPayouts, openSellerStripeDashboard,
} from '@/api/sellers'
import { formatMoney } from '@/api/store'
import { useAuth } from '@/context/AuthContext'
import Spinner from '@/components/ui/Spinner'
import usePageTitle from '@/hooks/usePageTitle'

const card = 'bg-bg-surface border border-border rounded-lg p-4 mb-6'
const btn = 'rounded-lg border border-border bg-bg-elevated px-3 py-2 text-sm hover:border-primary transition-colors disabled:opacity-50'
const primary = 'inline-block rounded-lg bg-primary hover:bg-primary-dark text-white px-4 py-2 text-sm font-medium disabled:opacity-50'
const input = 'mt-1 w-full rounded border border-border bg-bg-surface px-3 py-2 text-sm text-text-primary focus:outline-none focus:border-primary'
const fmtDate = (iso) => (iso ? new Date(iso).toLocaleDateString(undefined, { month: 'short', day: 'numeric', year: 'numeric' }) : '')

const SALE_STATUS = {
  owed: { label: 'Owed', cls: 'bg-brand-blue/20 text-[#9fb4ff]' },
  paid: { label: 'Paid out', cls: 'bg-accent-green/20 text-accent-green' },
  refunded: { label: 'Refunded', cls: 'bg-accent-red/20 text-accent-red' },
}

function SplitExplainer({ percent }) {
  return (
    <ul className="text-sm text-text-muted list-disc pl-5 space-y-1">
      <li>You list your tokens and ship your own orders from Store Admin.</li>
      <li>Your listings show in the Summit Store's Tokens tab, marked as sold and shipped by you.</li>
      <li>Buyers pay through the Summit website. Summit keeps <strong className="text-text-primary">{percent}%</strong> of item sales and covers Stripe's card fee from it. You get the rest, plus all the shipping you charge, since shipping is on you.</li>
      <li>Summit pays you through Stripe once an order is marked shipped. Stripe then sends it to your bank.</li>
      <li>Orders ship to the continental US only (lower 48 states and DC).</li>
    </ul>
  )
}

function InviteCard({ token, onAccepted }) {
  const [invite, setInvite] = useState(null)
  const [name, setName] = useState('')
  const [error, setError] = useState(null)
  const [busy, setBusy] = useState(false)

  useEffect(() => {
    getSellerInvite(token)
      .then((d) => { setInvite(d); setName(d.store_name) })
      .catch((e) => setError(e.message))
  }, [token])

  if (error && !invite) return <div className={card}><p className="text-accent-red text-sm">{error}</p></div>
  if (!invite) return <Spinner className="py-10" />
  if (invite.storefront_id) return null // already accepted by me: shown below

  const open = invite.status === 'open' && invite.for_you
  const accept = async () => {
    setBusy(true)
    setError(null)
    try {
      await acceptSellerInvite(token, name.trim())
      onAccepted()
    } catch (e) {
      setError(e.message)
    } finally {
      setBusy(false)
    }
  }

  return (
    <div className={card}>
      <h2 className="font-semibold text-text-primary mb-2">You're invited to sell in the Summit Store</h2>
      {invite.note && <p className="text-sm text-text-primary mb-3 whitespace-pre-line">{invite.note}</p>}
      <SplitExplainer percent={invite.summit_percent} />
      {open ? (
        <>
          <label className="block text-xs text-text-muted mt-4 max-w-sm">
            Your store's name (shown as "Sold and shipped by ..." on your listings)
            <input className={input} value={name} maxLength={60} onChange={(e) => setName(e.target.value)} aria-label="Store name" />
          </label>
          <button type="button" className={`${primary} mt-3`} disabled={busy || !name.trim()} onClick={accept}>
            Accept and set up my store
          </button>
          <p className="text-xs text-text-muted mt-2">This link works once and expires {fmtDate(invite.expires_at)}.</p>
        </>
      ) : (
        <p className="text-sm text-accent-red mt-3">
          {!invite.for_you ? 'This invite is for someone else.' : `This invite is ${invite.status}. Ask Summit for a new one.`}
        </p>
      )}
      {error && <p className="text-sm text-accent-red mt-2">{error}</p>}
    </div>
  )
}

function PayoutSetup({ seller, onChanged }) {
  const [email, setEmail] = useState('')
  const [entity, setEntity] = useState('individual')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState(null)

  const go = async (fn) => {
    setBusy(true)
    setError(null)
    try {
      const { url } = await fn()
      window.location.assign(url)
    } catch (e) {
      setError(e.message)
      setBusy(false)
    }
  }
  const started = seller.has_payout_account

  return (
    <div className="mt-3">
      {seller.seller_payouts_enabled ? (
        <p className="text-sm text-text-muted">
          <span className="text-accent-green font-medium">Payouts are set up.</span>{' '}
          {seller.is_active ? 'Your listings show in the Summit Store\'s Tokens tab.' : 'Your listings are hidden in the Summit Store right now. Ask Summit to show them.'}
        </p>
      ) : started ? (
        <p className="text-sm text-text-muted">Stripe still needs a few details before it can pay you. Pick up where you left off. Your listings show in the Summit Store once this is done.</p>
      ) : (
        <p className="text-sm text-text-muted">
          Step 1: set up payouts. Stripe asks for your ID details and bank account on its own secure page. Summit never sees them.
          Your listings show in the Summit Store's Tokens tab once this is done.
        </p>
      )}
      {!started && (
        <div className="flex flex-wrap gap-3 mt-3">
          <label className="block text-xs text-text-muted w-full max-w-sm">
            Email for Stripe
            <input type="email" className={input} value={email} onChange={(e) => setEmail(e.target.value)} placeholder="you@example.com" aria-label="Email for Stripe" />
          </label>
          <label className="block text-xs text-text-muted">
            Paid as
            <select className={input} value={entity} onChange={(e) => setEntity(e.target.value)} aria-label="Paid as">
              <option value="individual">Me (individual)</option>
              <option value="company">My business</option>
            </select>
          </label>
        </div>
      )}
      <div className="flex flex-wrap gap-2 mt-3">
        {!seller.seller_payouts_enabled && (
          <button type="button" className={primary} disabled={busy || (!started && !email.includes('@'))}
            onClick={() => go(() => startSellerPayoutSetup(seller.id, email, entity))}>
            {started ? 'Finish Stripe sign-up' : 'Set up payouts'}
          </button>
        )}
        {started && (
          <button type="button" className={btn} disabled={busy} onClick={() => go(() => openSellerStripeDashboard(seller.id))}>
            Open my Stripe dashboard
          </button>
        )}
        {started && !seller.seller_payouts_enabled && (
          <button type="button" className={btn} disabled={busy}
            onClick={async () => {
              setBusy(true)
              try { await refreshSellerPayouts(seller.id); onChanged() } catch (e) { setError(e.message) } finally { setBusy(false) }
            }}>
            Check again
          </button>
        )}
      </div>
      {error && <p className="text-sm text-accent-red mt-2">{error}</p>}
    </div>
  )
}

function SellerCard({ seller, holdDays, onChanged }) {
  const manager = seller.my_role === 'manager'
  return (
    <div className={card}>
      <div className="flex flex-wrap items-baseline justify-between gap-2">
        <h2 className="text-lg font-semibold text-text-primary">{seller.name}</h2>
        <span className="text-xs text-text-muted">Summit keeps {seller.summit_percent}% of item sales</span>
      </div>
      {manager ? <PayoutSetup seller={seller} onChanged={onChanged} /> : (
        <p className="text-sm text-text-muted mt-2">You help ship this store's orders. Its manager handles payouts.</p>
      )}

      <div className="mt-4 border-t border-border pt-4">
        <h3 className="font-medium text-text-primary mb-1">{seller.seller_payouts_enabled ? 'Step 2: list your tokens' : 'Then: list your tokens'}</h3>
        <p className="text-sm text-text-muted mb-3">
          Add listings (pictures, price, stock, shipping) and ship your orders in Store Admin.
          {' '}{seller.active_listings} listing{seller.active_listings === 1 ? '' : 's'} showing now.
        </p>
        {/* A full page load, so a just-accepted invite's Store Admin access is picked up */}
        <a href={`/admin/store?storefront=${seller.id}&tab=products`} className={btn}>Open Store Admin</a>
      </div>

      {manager && (
        <div className="mt-4 border-t border-border pt-4">
          <h3 className="font-medium text-text-primary mb-2">Your earnings</h3>
          <div className="grid grid-cols-2 sm:grid-cols-4 gap-2 mb-3">
            {[
              ['Owed to you', seller.owed_cents],
              ['Ready to pay', seller.payable_cents],
              ['Paid out', seller.paid_cents],
              ['Orders', null],
            ].map(([label, cents]) => (
              <div key={label} className="rounded border border-border bg-bg-elevated px-3 py-2">
                <div className="text-xs text-text-muted">{label}</div>
                <div className="text-text-primary font-semibold">{cents == null ? seller.sales : formatMoney(cents)}</div>
              </div>
            ))}
          </div>
          <p className="text-xs text-text-muted mb-3">
            An order is ready to pay {holdDays} day{holdDays === 1 ? '' : 's'} after you mark it shipped.
            Refunds go through Summit, since buyers pay Summit.
          </p>
          {seller.recent_sales?.length ? (<>
            {/* Phones: one card per order */}
            <ul className="sm:hidden divide-y divide-border/60">
              {seller.recent_sales.map((s) => {
                const st = SALE_STATUS[s.status] || SALE_STATUS.owed
                return (
                  <li key={s.id} className="py-2 text-sm">
                    <div className="flex items-center justify-between gap-2">
                      <span className="font-mono text-xs">{s.order_number}</span>
                      <span className={`text-xs font-medium px-2 py-0.5 rounded ${st.cls}`}>{st.label}</span>
                    </div>
                    <div className="flex items-center justify-between gap-2 mt-1">
                      <span className="text-text-muted text-xs">
                        {fmtDate(s.paid_at)} · {formatMoney(s.items_cents)} + {formatMoney(s.shipping_cents)} shipping − {formatMoney(s.summit_cents)} Summit
                      </span>
                      <span className="font-medium text-secondary">{formatMoney(s.seller_cents)}</span>
                    </div>
                    {s.status === 'owed' && (
                      <div className="text-xs text-text-muted mt-0.5">{s.payable_from ? `Ready ${fmtDate(s.payable_from)}` : 'Waiting to ship'}</div>
                    )}
                  </li>
                )
              })}
            </ul>
            <div className="hidden sm:block overflow-x-auto">
              <table className="w-full text-sm">
                <thead>
                  <tr className="text-left text-text-muted border-b border-border">
                    <th className="py-2 pr-3 font-medium">Order</th>
                    <th className="py-2 pr-3 font-medium">Items</th>
                    <th className="py-2 pr-3 font-medium">Shipping</th>
                    <th className="py-2 pr-3 font-medium">Summit</th>
                    <th className="py-2 pr-3 font-medium">You get</th>
                    <th className="py-2 font-medium">Status</th>
                  </tr>
                </thead>
                <tbody>
                  {seller.recent_sales.map((s) => {
                    const st = SALE_STATUS[s.status] || SALE_STATUS.owed
                    return (
                      <tr key={s.id} className="border-b border-border/50">
                        <td className="py-2 pr-3"><span className="font-mono text-xs">{s.order_number}</span><span className="block text-xs text-text-muted">{fmtDate(s.paid_at)}</span></td>
                        <td className="py-2 pr-3">{formatMoney(s.items_cents)}</td>
                        <td className="py-2 pr-3">{formatMoney(s.shipping_cents)}</td>
                        <td className="py-2 pr-3 text-text-muted">−{formatMoney(s.summit_cents)}</td>
                        <td className="py-2 pr-3 font-medium text-secondary">{formatMoney(s.seller_cents)}</td>
                        <td className="py-2">
                          <span className={`text-xs font-medium px-2 py-0.5 rounded ${st.cls}`}>{st.label}</span>
                          {s.status === 'owed' && (
                            <span className="block text-xs text-text-muted mt-0.5">
                              {s.payable_from ? `Ready ${fmtDate(s.payable_from)}` : 'Waiting to ship'}
                            </span>
                          )}
                        </td>
                      </tr>
                    )
                  })}
                </tbody>
              </table>
            </div>
          </>) : <p className="text-sm text-text-muted">No orders yet.</p>}
        </div>
      )}
    </div>
  )
}

export default function SellerSetup() {
  usePageTitle('Sell in the Summit Store')
  const { user, loading: authLoading } = useAuth()
  const [params, setParams] = useSearchParams()
  const token = params.get('invite')
  const [data, setData] = useState(null)
  const [error, setError] = useState(null)

  const load = useCallback(() => {
    getMySellerStores().then(setData).catch((e) => setError(e.message))
  }, [])

  useEffect(() => {
    if (!user) return
    load()
    if (params.get('stripe') === 'done') {
      // Back from Stripe: ask it whether sign-up is done
      getMySellerStores().then((d) => Promise.all(
        d.sellers.filter((s) => s.my_role === 'manager' && s.has_payout_account && !s.seller_payouts_enabled)
          .map((s) => refreshSellerPayouts(s.id).catch(() => null)),
      )).then(load)
    }
  }, [user]) // eslint-disable-line react-hooks/exhaustive-deps

  if (authLoading) return <Spinner className="py-20" />
  const next = `/sell${token ? `?invite=${encodeURIComponent(token)}` : ''}`
  return (
    <div className="max-w-3xl mx-auto">
      <h1 className="text-2xl font-display text-secondary mb-1">Sell in the Summit Store</h1>
      <p className="text-sm text-text-muted mb-6">For invited sellers: your tokens, your listings, your shipping. Payments go through the Summit website.</p>
      {!user ? (
        <div className={card}>
          <p className="text-sm text-text-muted mb-3">Log in with Discord to {token ? 'open your invite' : 'see your store'}.</p>
          <a href={`/auth/discord?next=${encodeURIComponent(next)}`} className={primary}>Log in with Discord</a>
        </div>
      ) : (
        <>
          {token && (
            <InviteCard
              token={token}
              onAccepted={() => { setParams({}, { replace: true }); load() }}
            />
          )}
          {error && <p className="text-accent-red text-sm mb-4">{error}</p>}
          {!data ? <Spinner className="py-10" /> : data.sellers.length ? (
            data.sellers.map((s) => <SellerCard key={s.id} seller={s} holdDays={data.hold_days} onChanged={load} />)
          ) : !token && (
            <div className={card}>
              <p className="text-sm text-text-muted">
                Selling in the Summit Store is by invite. If Summit sent you an invite link, open it while logged in.
              </p>
            </div>
          )}
        </>
      )}
    </div>
  )
}
