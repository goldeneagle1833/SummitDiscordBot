import { useEffect, useState } from 'react'
import { Link } from 'react-router-dom'
import { getProducts, formatMoney } from '@/api/store'
import usePageTitle from '@/hooks/usePageTitle'
import PageTabs from '@/components/ui/PageTabs'
import { HELP_TABS } from '@/utils/pageTabs'

// Mirrors the bot: TOP_CUT_SIZE and TOP_CUT_LADDER_SEEDS in
// discord-bot/services/postseason.py. Change both together.
const TOP_CUT_SIZE = 32
const LADDER_SEEDS = 8

// Summit season calendar. Every season starts on the 1st or the 16th and ends
// at 11:59 PM Eastern on its last day; the 3 days after are the postseason
// break. Ends carry their Eastern offset (-05:00 winter, -04:00 summer) so the
// page can show each viewer their own time zone. Summit Bot reads this list to
// answer "when does the season end?" questions, so keep it up to date and add
// new seasons here.
export const SEASON_CALENDAR = [
  { season: 8, start: '2026-10-04', end: '2026-11-12T23:59:00-05:00', days: 40 },
  { season: 9, start: '2026-11-16', end: '2026-12-28T23:59:00-05:00', days: 43 },
  { season: 10, start: '2027-01-01', end: '2027-02-12T23:59:00-05:00', days: 43 },
  { season: 11, start: '2027-02-16', end: '2027-03-28T23:59:00-04:00', days: 41 },
  { season: 12, start: '2027-04-01', end: '2027-05-12T23:59:00-04:00', days: 42 },
  { season: 13, start: '2027-05-16', end: '2027-06-27T23:59:00-04:00', days: 43 },
  { season: 14, start: '2027-07-01', end: '2027-08-12T23:59:00-04:00', days: 43 },
  { season: 15, start: '2027-08-16', end: '2027-09-27T23:59:00-04:00', days: 43 },
]

const BREAK_DAYS = 3

// Season start is midnight Eastern on its first day.
function seasonStart(row) {
  const offset = row.end.slice(-6)
  return new Date(`${row.start}T00:00:00${offset}`)
}

// 'ended' | 'break' (postseason after it) | 'live' | 'upcoming'
export function seasonStatus(row, now = new Date()) {
  const end = new Date(row.end)
  if (now < seasonStart(row)) return 'upcoming'
  if (now <= end) return 'live'
  if (now - end < BREAK_DAYS * 24 * 60 * 60 * 1000) return 'break'
  return 'ended'
}

const STATUS_TAG = {
  live: { label: 'Now playing', className: 'bg-primary/15 text-primary' },
  break: { label: 'Postseason', className: 'bg-primary/15 text-primary' },
  upcoming: null,
  ended: { label: 'Ended', className: 'bg-bg-elevated text-text-muted' },
}

function formatStart(iso) {
  const [y, m, d] = iso.split('-').map(Number)
  return new Date(y, m - 1, d).toLocaleDateString(undefined, { month: 'short', day: 'numeric', year: 'numeric' })
}

function formatEndDate(iso) {
  return new Date(iso).toLocaleDateString(undefined, { weekday: 'short', month: 'short', day: 'numeric', year: 'numeric' })
}

function formatEndTime(iso) {
  return new Date(iso).toLocaleTimeString(undefined, { hour: 'numeric', minute: '2-digit', timeZoneName: 'short' })
}

function SeasonCalendar() {
  const now = new Date()
  return (
    <div className="overflow-hidden rounded-soft border border-border">
      <table className="w-full text-sm">
        <thead className="bg-bg-elevated text-left">
          <tr>
            <th className="px-3 sm:px-4 py-2 font-medium">Season</th>
            <th className="px-3 sm:px-4 py-2 font-medium">Starts</th>
            <th className="px-3 sm:px-4 py-2 font-medium">Ends (your time)</th>
            <th className="hidden sm:table-cell px-4 py-2 font-medium text-right">Days</th>
          </tr>
        </thead>
        <tbody>
          {SEASON_CALENDAR.map((row) => {
            const status = seasonStatus(row, now)
            const tag = STATUS_TAG[status]
            return (
              <tr
                key={row.season}
                className={`border-t border-border ${status === 'ended' ? 'text-text-muted' : ''} ${
                  status === 'live' || status === 'break' ? 'bg-primary/5' : ''
                }`}
              >
                <td className="px-3 sm:px-4 py-2 align-top">
                  <span className="font-semibold">Season {row.season}</span>
                  {tag && (
                    <span className={`sm:ml-2 mt-1 sm:mt-0 block sm:inline-block w-fit whitespace-nowrap rounded-full px-2 py-0.5 text-xs ${tag.className}`}>
                      {tag.label}
                    </span>
                  )}
                </td>
                <td className="px-3 sm:px-4 py-2 align-top">{formatStart(row.start)}</td>
                <td className="px-3 sm:px-4 py-2 align-top">
                  <span className="block sm:inline">{formatEndDate(row.end)}</span>
                  <span className="block sm:inline text-text-muted sm:text-inherit">
                    <span className="hidden sm:inline">, </span>
                    {formatEndTime(row.end)}
                    <span className="sm:hidden"> · {row.days} days</span>
                  </span>
                </td>
                <td className="hidden sm:table-cell px-4 py-2 align-top text-right">{row.days}</td>
              </tr>
            )
          })}
        </tbody>
      </table>
    </div>
  )
}

// Details Bruce still has to confirm. Anything shown with <Tbc /> is a
// placeholder and must be filled in before this page ships.
function Tbc({ children = 'Details coming soon' }) {
  return (
    <span className="inline-block rounded-soft border border-dashed border-border px-2 py-0.5 text-xs text-text-muted">
      {children}
    </span>
  )
}

function Section({ id, title, children }) {
  return (
    <section id={id} className="bg-bg-surface border border-border rounded-soft p-6 space-y-4 scroll-mt-20">
      <h2 className="text-lg font-semibold">{title}</h2>
      <div className="space-y-3 text-sm leading-relaxed">{children}</div>
    </section>
  )
}

// The season ticket is the Summit Store listing set to give "Current season
// ticket" (its Discord role is the placeholder "season_ticket", so one listing
// works every season). Listings named like "Season 9 Ticket" that give a
// fixed role still count, as before. A "current season ticket" listing wins;
// among the rest the highest season number wins.
const CURRENT_SEASON_TICKET = 'season_ticket'
const TICKET_NAME = /season\s*(\d+)\s*ticket/i

export function findSeasonTicket(products) {
  let best = null
  for (const p of products || []) {
    const current = p?.discord_role_id === CURRENT_SEASON_TICKET
    const m = TICKET_NAME.exec(p?.name || '')
    if (!current && !m) continue
    const season = m ? Number(m[1]) : null
    const rank = [current ? 1 : 0, season ?? 0]
    if (!best || rank[0] > best.rank[0] || (rank[0] === best.rank[0] && rank[1] > best.rank[1])) {
      best = { season, product: p, rank }
    }
  }
  if (!best) return null
  const { rank, ...found } = best
  return found
}

function useSeasonTicket() {
  const [ticket, setTicket] = useState(null)
  useEffect(() => {
    let alive = true
    getProducts()
      .then((data) => { if (alive) setTicket(findSeasonTicket(data?.products)) })
      .catch(() => {})
    return () => { alive = false }
  }, [])
  return ticket
}

function TicketCard({ ticket }) {
  const p = ticket.product
  const soldOut = p.stock_quantity != null && p.stock_quantity <= 0
  return (
    <div className="rounded-soft border border-primary/40 bg-primary/5 p-4 flex flex-col sm:flex-row sm:items-center gap-3">
      <div className="flex-1 min-w-0">
        <p className="font-semibold">{p.name}</p>
        <p className="text-secondary font-semibold">{formatMoney(p.price_cents, p.currency)}</p>
      </div>
      {soldOut ? (
        <span className="text-text-muted text-sm">Sold out</span>
      ) : (
        <Link
          to="/store"
          className="inline-flex justify-center rounded-soft bg-primary px-4 py-2 text-sm font-semibold text-white hover:opacity-90"
        >
          Get a ticket
        </Link>
      )}
    </div>
  )
}

const STEPS = [
  { n: 1, title: 'Get a ticket', text: 'Ticket holders play for a top cut spot. Everyone else can still play ranked as Free Play.' },
  { n: 2, title: 'Climb the ladder', text: 'Play ranked games all season. Every game moves your season rating.' },
  { n: 3, title: `Make the top ${TOP_CUT_SIZE}`, text: `When the season ends, the top ${TOP_CUT_SIZE} ticket holders on the ladder qualify.` },
  { n: 4, title: 'Win the bracket', text: 'Qualifiers play a single bracket for the season prizes.' },
]

const PRIZE_ROWS = [
  { place: '1st' },
  { place: '2nd' },
  { place: '3rd-4th' },
  { place: '5th-8th' },
  { place: `9th-${TOP_CUT_SIZE}th` },
]

const JUMP_LINKS = [
  { href: '#schedule', label: 'Season calendar' },
  { href: '#tickets', label: 'Tickets' },
  { href: '#top-cut', label: 'Top cut' },
  { href: '#prizes', label: 'Prizes' },
  { href: '#faq', label: 'FAQ' },
]

export default function SummitFormat() {
  usePageTitle('Summit Format')
  const ticket = useSeasonTicket()
  const ticketProduct = ticket?.product

  return (
    <div className="max-w-3xl mx-auto space-y-6">
      <PageTabs tabs={HELP_TABS} label="Help pages" />

      <div className="space-y-2">
        <h1 className="text-2xl font-display text-secondary">How the Sorcerers Summit works</h1>
        <p className="text-sm text-text-muted">
          Every season is a ranked ladder that ends in a top {TOP_CUT_SIZE} bracket. Here's how tickets,
          the top cut and prizes fit together.
        </p>
        <nav aria-label="On this page" className="flex flex-wrap gap-2 pt-1">
          {JUMP_LINKS.map((l) => (
            <a
              key={l.href}
              href={l.href}
              className="rounded-soft border border-border px-3 py-1 text-xs text-text-muted hover:text-primary hover:border-primary"
            >
              {l.label}
            </a>
          ))}
        </nav>
      </div>

      <ol className="grid grid-cols-1 sm:grid-cols-2 gap-3">
        {STEPS.map((s) => (
          <li key={s.n} className="bg-bg-surface border border-border rounded-soft p-4 flex gap-3">
            <span className="flex h-7 w-7 shrink-0 items-center justify-center rounded-full bg-primary/15 text-primary text-sm font-semibold">
              {s.n}
            </span>
            <div className="text-sm">
              <p className="font-semibold">{s.title}</p>
              <p className="text-text-muted">{s.text}</p>
            </div>
          </li>
        ))}
      </ol>

      <Section id="schedule" title="Season calendar">
        <ul className="list-disc pl-5 space-y-1">
          <li>Seasons run about 43 days with a 3-day break between them. Every season starts on the 1st or the 16th.</li>
          <li>
            The pattern: the 1st through the 12th of the next month, then the 16th through 3 days before the end
            of the month after.
          </li>
          <li>Seasons are 41 to 43 days long. Season 8 was 40 days because it started Oct 4.</li>
          <li>Each season ends at 11:59 PM Eastern on its last day. The end times below show in your own time zone.</li>
        </ul>
        <SeasonCalendar />
        <h3 className="font-semibold pt-2">When a season ends</h3>
        <ol className="list-decimal pl-5 space-y-1">
          <li>The season is archived and the top {TOP_CUT_SIZE} ticket holders make the top cut (each player counts once).</li>
          <li>The Post Season Bracket is drafted. See <a href="#top-cut" className="text-primary hover:underline">Top cut</a> for how seeds work.</li>
          <li>
            The bracket is played during the 3-day break. No rating moves during the break, but Casual and Limited
            stay open.
          </li>
          <li>The next season starts on the 1st or the 16th, right after the break.</li>
        </ol>
      </Section>

      <Section id="tickets" title="Tickets">
        <p>
          A season ticket is what puts you in the running for the top cut. Without one you can still play every
          ranked game, and you'll show up in the Free Play section of the leaderboard.
        </p>
        {ticket && <TicketCard ticket={ticket} />}
        {ticketProduct?.description && (
          <p className="whitespace-pre-line text-text-muted">{ticketProduct.description}</p>
        )}
        <dl className="grid grid-cols-1 sm:grid-cols-[10rem_1fr] gap-x-4 gap-y-2">
          <dt className="font-medium">Price</dt>
          <dd>
            {ticketProduct ? formatMoney(ticketProduct.price_cents, ticketProduct.currency) : <Tbc />}
          </dd>
          <dt className="font-medium">Where to buy</dt>
          <dd>
            {ticketProduct ? (
              <Link to="/store" className="text-primary hover:underline">The Summit Store</Link>
            ) : (
              <Tbc />
            )}
          </dd>
          <dt className="font-medium">When sales close</dt>
          <dd>Tickets stay on sale for the whole season, until it ends at 11:59 PM Eastern on its last day.</dd>
          <dt className="font-medium">Buying mid-season</dt>
          <dd>
            Buy in the first week of the season and nothing changes. After that, any avatar rated above 1500
            is reset to 1500 when you get your ticket, and anything at or below 1500 stays where it is. If
            you've played 2 or fewer games this season, nothing is reset. The store shows you exactly what would change before you pay.
          </dd>
        </dl>
      </Section>

      <Section id="top-cut" title="Top cut">
        <p>
          When the season ends, the top {TOP_CUT_SIZE} ticket holders on the season ladder make the top cut.
          Each player counts once, so a second avatar never takes someone else's spot.
        </p>
        <ul className="list-disc pl-5 space-y-1">
          <li>Seeds 1 to {LADDER_SEEDS} keep their ladder order.</li>
          <li>Seeds {LADDER_SEEDS + 1} to {TOP_CUT_SIZE} are drawn at random.</li>
          <li>A full {TOP_CUT_SIZE} means nobody gets a bye. If fewer qualify, byes go to the top seeds.</li>
          <li>Qualifiers get the Top Cut role and access to the Top Cut channel on Discord.</li>
        </ul>
        <dl className="grid grid-cols-1 sm:grid-cols-[10rem_1fr] gap-x-4 gap-y-2">
          <dt className="font-medium">Match format</dt>
          <dd><Tbc /></dd>
          <dt className="font-medium">Where it's played</dt>
          <dd><Tbc /></dd>
          <dt className="font-medium">When it's played</dt>
          <dd>During the 3-day break before the next season starts.</dd>
        </dl>
        <p>
          The bracket goes up on the <Link to="/brackets" className="text-primary hover:underline">Season Top Cut</Link> page
          once it's published.
        </p>
      </Section>

      <Section id="prizes" title="Prizes">
        <div className="overflow-hidden rounded-soft border border-border">
          <table className="w-full text-sm">
            <thead className="bg-bg-elevated text-left">
              <tr>
                <th className="px-4 py-2 font-medium w-32">Place</th>
                <th className="px-4 py-2 font-medium">Prize</th>
              </tr>
            </thead>
            <tbody>
              {PRIZE_ROWS.map((row) => (
                <tr key={row.place} className="border-t border-border">
                  <td className="px-4 py-2 font-medium">{row.place}</td>
                  <td className="px-4 py-2"><Tbc /></td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </Section>

      <Section id="faq" title="FAQ">
        <div>
          <p className="font-medium">When does the season end?</p>
          <p className="text-text-muted">
            At 11:59 PM Eastern on its last day. The <a href="#schedule" className="text-primary hover:underline">season
            calendar</a> above lists every season's start and end, with the end shown in your own time zone.
          </p>
        </div>
        <div>
          <p className="font-medium">Do I need a ticket to play ranked?</p>
          <p className="text-text-muted">
            No. Anyone can play ranked. The ticket only decides who can qualify for the top cut.
          </p>
        </div>
        <div>
          <p className="font-medium">Where can I see where I stand?</p>
          <p className="text-text-muted">
            The <Link to="/" className="text-primary hover:underline">leaderboard</Link> shows the season ladder,
            and the leaderboard channel on Discord splits it into Ticket Holders and Free Play after every game.
          </p>
        </div>
      </Section>
    </div>
  )
}
