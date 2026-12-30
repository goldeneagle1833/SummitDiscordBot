import { useCallback, useEffect, useState } from 'react'
import {
  adminGetSellers, adminCreateSellerInvite, adminCancelSellerInvite, adminUpdateSellerSettings,
  adminSetSellerPercent, adminRefreshSeller, adminPaySeller, adminReverseSellerSale,
} from '@/api/sellers'
import { adminSearchUsers, formatMoney } from '@/api/store'
import Spinner from '@/components/ui/Spinner'

const card = 'bg-bg-surface border border-border rounded-lg p-4 mb-6'
const input = 'rounded border border-border bg-bg-surface px-3 py-2 text-sm text-text-primary focus:outline-none focus:border-primary'
const btn = 'rounded border border-border bg-bg-elevated px-3 py-1.5 text-sm hover:border-primary transition-colors disabled:opacity-50'
const primary = 'rounded bg-primary hover:bg-primary-dark text-white px-4 py-2 text-sm font-medium disabled:opacity-50'
const fmtDate = (iso) => (iso ? new Date(iso).toLocaleDateString(undefined, { month: 'short', day: 'numeric' }) : '')

function MemberSearch({ picked, onPick }) {
  const [q, setQ] = useState('')
  const [results, setResults] = useState([])
  useEffect(() => {
    if (q.trim().length < 2) { setResults([]); return undefined }
    const t = setTimeout(() => {
      adminSearchUsers(q.trim()).then((d) => setResults(d.users || [])).catch(() => setResults([]))
    }, 250)
    return () => clearTimeout(t)
  }, [q])
  if (picked) {
    return (
      <span className="text-sm">
        For <strong>{picked.display_name}</strong>{' '}
        <button type="button" className="text-primary hover:underline" onClick={() => onPick(null)}>change</button>
      </span>
    )
  }
  return (
    <div className="relative">
      <input className={`${input} w-full`} value={q} onChange={(e) => setQ(e.target.value)}
        placeholder="Optional: only this player can use it" aria-label="Invite a player" />
      {results.length > 0 && (
        <ul className="absolute z-20 mt-1 w-full max-h-56 overflow-auto rounded border border-border bg-bg-surface shadow-lg">
          {results.map((u) => (
            <li key={u.user_id}>
              <button type="button" className="w-full text-left px-3 py-2 text-sm hover:bg-white/5"
                onClick={() => { onPick(u); setQ('') }}>{u.display_name}</button>
            </li>
          ))}
        </ul>
      )}
    </div>
  )
}

function InviteForm({ defaultPercent, onCreated }) {
  const [name, setName] = useState('')
  const [percent, setPercent] = useState(String(defaultPercent))
  const [note, setNote] = useState('')
  const [player, setPlayer] = useState(null)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState(null)
  const [made, setMade] = useState(null)

  const submit = async (e) => {
    e.preventDefault()
    setBusy(true)
    setError(null)
    try {
      const invite = await adminCreateSellerInvite({
        store_name: name.trim(), summit_percent: Number(percent), note: note.trim(),
        invited_user_id: player?.user_id, invited_username: player?.display_name,
      })
      setMade(invite)
      setName(''); setNote(''); setPlayer(null)
      onCreated()
    } catch (err) {
      setError(err.message)
    } finally {
      setBusy(false)
    }
  }

  return (
    <form className={card} onSubmit={submit}>
      <h2 className="font-semibold text-text-primary mb-1">Invite a seller</h2>
      <p className="text-sm text-text-muted mb-3">
        Makes a private link. The person who opens it (logged in with Discord) sets up Stripe payouts, then lists
        their tokens (shown in the Tokens tab as sold and shipped by them) and ships their own orders. Buyers pay Summit; Summit keeps its cut
        of the items and pays the seller the rest plus shipping.
      </p>
      <div className="grid gap-3 sm:grid-cols-[2fr_1fr]">
        <label className="text-xs text-text-muted">Store name
          <input className={`${input} w-full mt-1`} value={name} maxLength={60} onChange={(e) => setName(e.target.value)} placeholder="Posey Tokens" />
        </label>
        <label className="text-xs text-text-muted">Summit's cut of item sales (%)
          <input className={`${input} w-full mt-1`} type="number" min="0" max="100" value={percent} onChange={(e) => setPercent(e.target.value)} />
        </label>
      </div>
      <div className="mt-3"><MemberSearch picked={player} onPick={setPlayer} /></div>
      <label className="block text-xs text-text-muted mt-3">Note shown on the invite (optional)
        <textarea className={`${input} w-full mt-1`} rows={2} maxLength={500} value={note} onChange={(e) => setNote(e.target.value)} />
      </label>
      <button type="submit" className={`${primary} mt-3`} disabled={busy || !name.trim() || percent === ''}>Make invite link</button>
      {player && <p className="text-xs text-text-muted mt-1">The bot DMs {player.display_name} the link.</p>}
      {error && <p className="text-sm text-accent-red mt-2">{error}</p>}
      {made?.url && (
        <div className="mt-3 rounded border border-accent-green/40 bg-accent-green/10 px-3 py-2 text-sm">
          Invite ready for {made.store_name}. Send this link (works once, 14 days):
          <div className="flex flex-wrap items-center gap-2 mt-1">
            <code className="break-all text-xs">{made.url}</code>
            <button type="button" className={btn} onClick={() => navigator.clipboard?.writeText(made.url)}>Copy</button>
          </div>
        </div>
      )}
    </form>
  )
}

function SellerRow({ seller, onChanged }) {
  const [percent, setPercent] = useState(String(seller.summit_percent ?? ''))
  const [busy, setBusy] = useState(false)
  const [msg, setMsg] = useState(null)
  const run = async (fn, ok) => {
    setBusy(true); setMsg(null)
    try { const r = await fn(); setMsg({ ok: true, text: ok(r) }); onChanged() } catch (e) { setMsg({ ok: false, text: e.message }) } finally { setBusy(false) }
  }
  const owner = seller.team?.find((t) => t.role === 'manager')
  return (
    <div className="border border-border rounded-lg p-3 bg-bg-elevated">
      <div className="flex flex-wrap items-baseline justify-between gap-2">
        <div>
          <span className="font-semibold text-text-primary">{seller.name}</span>
          <span className="text-xs text-text-muted ml-2">{owner ? `run by ${owner.username}` : ''}</span>
        </div>
        <span className="text-xs">
          {seller.seller_payouts_enabled
            ? <span className="text-accent-green">Payouts ready</span>
            : <span className="text-secondary">{seller.has_payout_account ? 'Stripe sign-up unfinished' : 'No payout account yet'}</span>}
          {' · '}{seller.is_active ? 'Listings showing' : 'Hidden'}{' · '}{seller.active_listings} listing{seller.active_listings === 1 ? '' : 's'}
        </span>
      </div>
      <div className="grid grid-cols-2 sm:grid-cols-5 gap-2 my-3 text-sm">
        {[['Sales', seller.sales, false], ['Summit kept', seller.summit_cents, true], ['Owed', seller.owed_cents, true],
          ['Ready to pay', seller.payable_cents, true], ['Paid out', seller.paid_cents, true]].map(([l, v, money]) => (
          <div key={l}><div className="text-xs text-text-muted">{l}</div><div className="font-medium">{money ? formatMoney(v) : v}</div></div>
        ))}
      </div>
      <div className="flex flex-wrap items-center gap-2">
        <label className="text-xs text-text-muted flex items-center gap-1">Summit %
          <input className={`${input} w-20 py-1`} type="number" min="0" max="100" value={percent} onChange={(e) => setPercent(e.target.value)} aria-label={`Summit percent for ${seller.name}`} />
        </label>
        <button type="button" className={btn} disabled={busy || percent === String(seller.summit_percent)}
          onClick={() => run(() => adminSetSellerPercent(seller.id, Number(percent)), () => 'Saved. Sales already made keep their old cut.')}>Save %</button>
        <button type="button" className={btn} disabled={busy || !seller.payable_cents || !seller.seller_payouts_enabled}
          onClick={() => run(() => adminPaySeller(seller.id), (r) => `Paid ${formatMoney(r.amount_cents)} for ${r.sales} order${r.sales === 1 ? '' : 's'}${r.errors?.length ? `. Problems: ${r.errors.join('; ')}` : ''}`)}>
          Pay now{seller.payable_cents ? ` (${formatMoney(seller.payable_cents)})` : ''}
        </button>
        {seller.has_payout_account && !seller.seller_payouts_enabled && (
          <button type="button" className={btn} disabled={busy}
            onClick={() => run(() => adminRefreshSeller(seller.id), (r) => (r.payouts_enabled ? 'Stripe says payouts are ready.' : 'Stripe says sign-up still isn\'t finished.'))}>Check Stripe</button>
        )}
        <a className="text-sm text-primary hover:underline" href={`/admin/store?storefront=${seller.id}`}>Orders and listings</a>
      </div>
      {msg && <p className={`text-sm mt-2 ${msg.ok ? 'text-accent-green' : 'text-accent-red'}`}>{msg.text}</p>}
    </div>
  )
}

const SALE_LABEL = { owed: 'Owed', paid: 'Paid out', refunded: 'Refunded' }

export default function SellersAdmin() {
  const [data, setData] = useState(null)
  const [error, setError] = useState(null)
  const [settingsMsg, setSettingsMsg] = useState(null)
  const load = useCallback(() => { adminGetSellers().then(setData).catch((e) => setError(e.message)) }, [])
  useEffect(load, [load])

  if (error) return <p className="text-accent-red">{error}</p>
  if (!data) return <Spinner className="py-10" />
  const { settings } = data
  const saveSetting = async (body) => {
    setSettingsMsg(null)
    try { await adminUpdateSellerSettings(body); load() } catch (e) { setSettingsMsg(e.message) }
  }
  const openInvites = data.invites.filter((i) => i.status === 'open')
  const usedInvites = data.invites.filter((i) => i.status !== 'open').slice(0, 10)

  return (
    <div>
      {!data.stripe_configured && <p className="text-sm text-accent-red mb-4">Stripe isn't configured on this server, so payouts can't run.</p>}
      <InviteForm defaultPercent={settings.default_percent} onCreated={load} />

      {(openInvites.length > 0 || usedInvites.length > 0) && (
        <div className={card}>
          <h2 className="font-semibold text-text-primary mb-2">Invites</h2>
          <ul className="divide-y divide-border/60 text-sm">
            {[...openInvites, ...usedInvites].map((i) => (
              <li key={i.id} className="py-2 flex flex-wrap items-center gap-2 justify-between">
                <span>
                  <strong>{i.store_name}</strong> · {i.summit_percent}%
                  {i.invited_username && <> · for {i.invited_username}</>}
                  <span className="text-text-muted"> · {i.status === 'open' ? `expires ${fmtDate(i.expires_at)}` : i.status}</span>
                </span>
                {i.status === 'open' && (
                  <span className="flex gap-2">
                    <button type="button" className={btn} onClick={() => navigator.clipboard?.writeText(i.url)}>Copy link</button>
                    <button type="button" className={btn} onClick={async () => { await adminCancelSellerInvite(i.id).catch(() => null); load() }}>Cancel</button>
                  </span>
                )}
              </li>
            ))}
          </ul>
        </div>
      )}

      <div className={card}>
        <h2 className="font-semibold text-text-primary mb-3">Sellers</h2>
        {data.sellers.length ? (
          <div className="space-y-3">{data.sellers.map((s) => <SellerRow key={s.id} seller={s} onChanged={load} />)}</div>
        ) : <p className="text-sm text-text-muted">No sellers yet. Make an invite above.</p>}
      </div>

      <div className={card}>
        <h2 className="font-semibold text-text-primary mb-2">Payout rules</h2>
        <label className="flex items-center gap-2 text-sm">
          <input type="checkbox" checked={settings.auto_payouts} onChange={(e) => saveSetting({ auto_payouts: e.target.checked })} />
          Pay sellers automatically (every 30 minutes, for orders that are ready)
        </label>
        <div className="flex flex-wrap gap-4 mt-3 text-sm">
          <label className="flex items-center gap-2">Ready to pay
            <input className={`${input} w-20 py-1`} type="number" min="0" max="60" defaultValue={settings.hold_days}
              onBlur={(e) => e.target.value !== String(settings.hold_days) && saveSetting({ hold_days: Number(e.target.value) })} aria-label="Hold days" />
            days after an order is marked shipped
          </label>
          <label className="flex items-center gap-2">Default Summit cut for new invites
            <input className={`${input} w-20 py-1`} type="number" min="0" max="100" defaultValue={settings.default_percent}
              onBlur={(e) => e.target.value !== String(settings.default_percent) && saveSetting({ default_percent: Number(e.target.value) })} aria-label="Default percent" />%
          </label>
        </div>
        <p className="text-xs text-text-muted mt-2">Stripe's card fee comes out of Summit's cut. Refunds of seller orders are done by Summit in Stripe, then marked refunded here in the order queue.</p>
        {settingsMsg && <p className="text-sm text-accent-red mt-2">{settingsMsg}</p>}
      </div>

      <div className={card}>
        <h2 className="font-semibold text-text-primary mb-2">Seller sales</h2>
        {data.sales.length ? (
          <div className="overflow-x-auto">
            <table className="w-full text-sm">
              <thead>
                <tr className="text-left text-text-muted border-b border-border">
                  <th className="py-2 pr-3 font-medium">Order</th><th className="py-2 pr-3 font-medium">Seller</th>
                  <th className="py-2 pr-3 font-medium">Total</th><th className="py-2 pr-3 font-medium">Summit</th>
                  <th className="py-2 pr-3 font-medium">Seller gets</th><th className="py-2 font-medium">Status</th>
                </tr>
              </thead>
              <tbody>
                {data.sales.map((s) => (
                  <tr key={s.id} className="border-b border-border/50">
                    <td className="py-2 pr-3 font-mono text-xs">{s.order_number}<span className="block font-sans text-text-muted">{fmtDate(s.paid_at)} · {s.order_status}</span></td>
                    <td className="py-2 pr-3">{s.storefront_name}</td>
                    <td className="py-2 pr-3">{formatMoney(s.items_cents + s.shipping_cents)}</td>
                    <td className="py-2 pr-3">{formatMoney(s.summit_cents)} <span className="text-xs text-text-muted">({s.summit_percent}%)</span></td>
                    <td className="py-2 pr-3">{formatMoney(s.seller_cents)}</td>
                    <td className="py-2">
                      {SALE_LABEL[s.status] || s.status}
                      {s.transfer_error && <span className="block text-xs text-accent-red">{s.transfer_error}</span>}
                      {s.reversal_needed && (
                        <button type="button" className={`${btn} mt-1`}
                          onClick={async () => { try { await adminReverseSellerSale(s.id) } catch (e) { setSettingsMsg(e.message) } load() }}>
                          Reverse payout
                        </button>
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        ) : <p className="text-sm text-text-muted">No seller sales yet.</p>}
      </div>
    </div>
  )
}
