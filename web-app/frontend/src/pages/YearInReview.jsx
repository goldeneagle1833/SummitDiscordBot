import { useEffect, useMemo, useState } from 'react'
import { Link, useSearchParams } from 'react-router-dom'
import { BarChart, Bar, XAxis, YAxis, Tooltip, ResponsiveContainer, Cell } from 'recharts'
import { getMyYearReview, trackYearReview } from '@/api/yearReview'
import { cardImageUrl } from '@/api/articles'
import Spinner from '@/components/ui/Spinner'
import ViewCount from '@/components/ui/ViewCount'
import AvatarArtCard, { useAvatarArt } from '@/components/player/AvatarArtCard'
import { getAvatarImagePath } from '@/utils/avatarBadges'
import { sizedImage } from '@/utils/sizedImage'
import { getWinRateColor } from '@/utils/winRateColor'
import { canvasToFile, downloadFile, drawShareCard, shareFile } from '@/utils/yearReviewImage'
import useViewCount from '@/hooks/useViewCount'
import usePageTitle from '@/hooks/usePageTitle'

const ELEMENT_FILE = { Earth: 'earth.png', Fire: 'fire.png', Water: 'water.png', Air: 'wind.png' }
const MONTHS = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec']

const fmt = (n) => (n ?? 0).toLocaleString('en-US')

function longDate(value) {
  if (!value) return null
  const d = new Date(`${String(value).slice(0, 10)}T12:00:00`)
  if (Number.isNaN(d.getTime())) return null
  return d.toLocaleDateString(undefined, { month: 'long', day: 'numeric' })
}

function hoursText(minutes) {
  if (!minutes) return null
  const h = Math.round(minutes / 60)
  return h >= 1 ? `${fmt(h)} hour${h === 1 ? '' : 's'}` : `${minutes} minutes`
}

function Section({ title, note, children }) {
  return (
    <section className="mt-8">
      <div className="flex items-baseline justify-between gap-3 mb-3">
        <h2 className="font-display text-2xl text-secondary">{title}</h2>
        {note && <span className="text-xs text-text-muted">{note}</span>}
      </div>
      {children}
    </section>
  )
}

/** A square-ish highlight tile: small label, big value, optional detail line. */
function Tile({ label, value, detail, gold = false }) {
  if (value == null || value === '') return null
  return (
    <div className="bg-bg-surface border border-border rounded-xl p-4 flex flex-col justify-between min-h-[7.5rem]">
      <div className="text-xs uppercase tracking-wide text-text-muted">{label}</div>
      <div>
        <div className={`text-2xl sm:text-3xl font-extrabold leading-tight tabular-nums break-words ${gold ? 'text-secondary' : 'text-text-primary'}`}>
          {value}
        </div>
        {detail && <div className="text-sm text-text-muted mt-1">{detail}</div>}
      </div>
    </div>
  )
}

function Record({ r }) {
  if (!r) return null
  return (
    <span className="tabular-nums">
      {fmt(r.wins)}-{fmt(r.losses)}
      {r.win_rate != null && (
        <span className="ml-1.5 font-semibold" style={{ color: getWinRateColor(r.win_rate) }}>{r.win_rate}%</span>
      )}
    </span>
  )
}

function AvatarTile({ label, entry, imageFiles }) {
  if (!entry) return null
  return (
    <AvatarArtCard name={entry.name} imageFiles={imageFiles} to={`/avatar/${encodeURIComponent(entry.name)}`} className="min-h-[9rem]">
      <div className="text-xs uppercase tracking-wide text-white/80">{label}</div>
      <div className="mt-auto">
        <div className="text-xl font-bold text-white">{entry.name}</div>
        <div className="text-sm text-white/85">
          {fmt(entry.games)} games<span className="hidden sm:inline"> · </span><br className="sm:hidden" /><Record r={entry} />
        </div>
      </div>
    </AvatarArtCard>
  )
}

/** Limited format year, shown only when the player has Limited games. */
function LimitedSection({ limited, imageFiles }) {
  if (!limited?.games) return null
  const run = limited.best_run
  return (
    <Section title="Limited" note="Limited games only, kept apart from your Constructed numbers">
      <div className="grid grid-cols-2 md:grid-cols-4 gap-3">
        <Tile label="Limited games" value={fmt(limited.games)} detail={<Record r={limited} />} gold />
        <Tile
          label="Best run"
          value={run ? `${run.wins}-${run.losses}` : null}
          detail={run ? [run.avatar, `${fmt(limited.runs)} ${limited.runs === 1 ? 'run' : 'runs'} this year`].filter(Boolean).join(' · ') : null}
          gold
        />
        <Tile label="Longest win streak" value={limited.streak >= 2 ? `${limited.streak}` : null} />
        <Tile label="Different opponents" value={limited.opponents ? fmt(limited.opponents) : null} />
        <Tile label="Going first" value={limited.going_first ? `${limited.going_first.win_rate}%` : null} detail={limited.going_first ? `${fmt(limited.going_first.games)} games` : null} />
        <Tile label="Going second" value={limited.going_second ? `${limited.going_second.win_rate}%` : null} detail={limited.going_second ? `${fmt(limited.going_second.games)} games` : null} />
      </div>
      {limited.avatars?.length > 0 && (
        <div className="grid grid-cols-1 sm:grid-cols-3 gap-3 mt-3">
          {limited.avatars.map((a, i) => (
            <AvatarTile key={a.name} label={i === 0 ? 'Most played in Limited' : `#${i + 1} in Limited`} entry={a} imageFiles={imageFiles} />
          ))}
        </div>
      )}
      {limited.elements?.length > 0 && (
        <div className="flex flex-wrap gap-2 mt-3">
          {limited.elements.map((e) => (
            <span key={e.name} className="bg-bg-surface border border-border rounded-full px-3 py-1.5 text-sm">
              <span className="text-text-primary font-semibold">{e.name}</span>{' '}
              <span className="text-text-muted">{fmt(e.games)} games · <Record r={e} /></span>
            </span>
          ))}
        </div>
      )}
      {limited.finishes?.length > 0 && (
        <div className="bg-bg-surface border border-border rounded-xl divide-y divide-border mt-3">
          {limited.finishes.map((f) => (
            <div key={f.event} className="flex items-center justify-between gap-3 px-4 py-3">
              <div className="font-semibold text-text-primary truncate">{f.event}</div>
              <div className="text-secondary font-semibold whitespace-nowrap">Finished #{f.rank}</div>
            </div>
          ))}
        </div>
      )}
    </Section>
  )
}

function MonthChart({ months }) {
  // Phones get one-letter month names so all twelve fit
  const narrow = typeof window !== 'undefined' && window.matchMedia?.('(max-width: 639px)').matches
  const data = (months || []).map((m) => ({
    name: narrow ? MONTHS[m.month - 1][0] : MONTHS[m.month - 1],
    key: m.month,
    full: MONTHS[m.month - 1],
    games: m.games,
    wins: m.wins,
  }))
  const max = Math.max(0, ...data.map((d) => d.games))
  if (!max) return null
  return (
    <div className="bg-bg-surface border border-border rounded-xl p-4 h-64">
      <ResponsiveContainer width="100%" height="100%">
        <BarChart data={data} margin={{ top: 8, right: 4, left: -20, bottom: 0 }}>
          <XAxis dataKey="name" tick={{ fill: '#8b949e', fontSize: 12 }} axisLine={false} tickLine={false} interval={0} />
          <YAxis tick={{ fill: '#8b949e', fontSize: 12 }} axisLine={false} tickLine={false} allowDecimals={false} />
          <Tooltip
            cursor={{ fill: 'rgba(255,255,255,0.05)' }}
            contentStyle={{ background: '#161b22', border: '1px solid #30363d', borderRadius: 8 }}
            labelStyle={{ color: '#f0f6fc' }}
            itemStyle={{ color: '#ffd700' }}
            labelFormatter={(_label, items) => items?.[0]?.payload?.full || _label}
            formatter={(value, _name, item) => [`${value} games (${item.payload.wins} wins)`, '']}
            separator=""
          />
          <Bar dataKey="games" radius={[4, 4, 0, 0]}>
            {data.map((d) => (
              <Cell key={d.key} fill={d.games === max ? '#ffd700' : '#3653a0'} />
            ))}
          </Bar>
        </BarChart>
      </ResponsiveContainer>
    </div>
  )
}

function PetCard({ pet }) {
  return (
    <Section title="Your pet card" note="Also on your share image">
      <Link
        to={`/card/${encodeURIComponent(pet.name)}`}
        className="flex gap-4 items-center bg-bg-surface border border-secondary/40 rounded-xl p-4 hover:border-secondary/70 transition-colors"
      >
        {pet.image ? (
          <img src={cardImageUrl(pet.image)} alt={pet.name} loading="lazy" className="w-24 sm:w-32 aspect-[63/88] object-cover rounded-lg shrink-0" />
        ) : (
          <div className="w-24 sm:w-32 aspect-[63/88] bg-bg-raised rounded-lg shrink-0" />
        )}
        <div className="min-w-0">
          <div className="text-2xl sm:text-3xl font-extrabold text-text-primary">{pet.name}</div>
          <p className="mt-2 text-text-primary">
            In <strong className="text-secondary">{pet.my_rate}%</strong> of your games, against{' '}
            <strong>{pet.others_rate}%</strong> for everyone else
            {pet.times_more ? <> (<strong className="text-secondary">{pet.times_more}x</strong> more)</> : null}.
          </p>
          <p className="text-sm text-text-muted mt-1">
            {fmt(pet.games)} games · {pet.win_rate}% wins when you played it
          </p>
        </div>
      </Link>
    </Section>
  )
}

const SHARE_ICON = (
  <svg aria-hidden="true" viewBox="0 0 24 24" className="w-4 h-4" fill="none" stroke="currentColor" strokeWidth="2.2" strokeLinecap="round" strokeLinejoin="round">
    <path d="M4 12v7a2 2 0 002 2h12a2 2 0 002-2v-7" /><path d="M16 6l-4-4-4 4" /><path d="M12 2v13" />
  </svg>
)

function SharePreview({ file, url, filename, year, onClose }) {
  const [canShare] = useState(() => {
    try { return !!navigator.canShare?.({ files: [file] }) } catch { return false }
  })
  useEffect(() => {
    const onKey = (e) => { if (e.key === 'Escape') onClose() }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [onClose])
  return (
    <div className="fixed inset-0 z-50 bg-black/80 flex items-center justify-center p-4" onClick={onClose} role="dialog" aria-modal="true" aria-label="Your share image">
      <div className="bg-bg-surface border border-border rounded-soft p-4 max-w-md w-full max-h-full overflow-auto" onClick={(e) => e.stopPropagation()}>
        <img src={url} alt="Your Year in Review share image" className="w-full rounded-lg" />
        <p className="text-xs text-text-muted mt-2">On a phone you can also press and hold the picture to save it.</p>
        <div className="mt-3 flex flex-wrap gap-2">
          {canShare && (
            <button type="button" onClick={() => shareFile(file).then((done) => {
              if (done === 'shared') trackYearReview('share', year)
              else if (done === 'cancelled') trackYearReview('share_cancel', year)
            })} className="inline-flex items-center gap-2 bg-secondary text-black font-semibold px-4 py-2 rounded-soft hover:bg-secondary-hover">
              {SHARE_ICON} Share
            </button>
          )}
          <button type="button" onClick={() => { downloadFile(file, filename); trackYearReview('download', year) }} className={`px-4 py-2 rounded-soft font-semibold ${canShare ? 'bg-bg-elevated text-text-primary' : 'bg-secondary text-black hover:bg-secondary-hover'}`}>
            Download
          </button>
          <button type="button" onClick={onClose} className="px-4 py-2 rounded-soft bg-bg-elevated text-text-primary ml-auto">Close</button>
        </div>
      </div>
    </div>
  )
}

function ShareButton({ review, artUrl }) {
  const filename = `summit-${review.year}-year-in-review.png`
  const petImageUrl = review.cards?.pet?.image ? cardImageUrl(review.cards.pet.image) : null
  // Draw the image as soon as the page loads, so a tap can open the share
  // sheet right away (phones block sharing once the tap is a moment old).
  const job = useMemo(() => ({ promise: null, file: null }), [review, artUrl, petImageUrl])
  const [state, setState] = useState(null)
  const [preview, setPreview] = useState(null)

  const prepare = () => {
    if (!job.promise) {
      job.promise = drawShareCard(review, { artUrl, petImageUrl })
        .then((canvas) => canvasToFile(canvas, filename))
        .then((file) => { job.file = file; return file })
      job.promise.catch(() => { job.promise = null })
    }
    return job.promise
  }

  useEffect(() => {
    prepare().catch(() => {})
  }, [job]) // eslint-disable-line react-hooks/exhaustive-deps

  useEffect(() => () => { if (preview) URL.revokeObjectURL(preview.url) }, [preview])

  const showPreview = (file) => {
    trackYearReview('preview', review.year)
    setPreview({ file, url: URL.createObjectURL(file) })
  }

  const onClick = async () => {
    setState(null)
    let file = job.file
    // Computers (mouse, no touch) see the picture first, with Share/Download
    // buttons; phones go straight to the share sheet.
    const isPhone = typeof window !== 'undefined' && window.matchMedia?.('(pointer: coarse)').matches
    if (file && !isPhone) {
      showPreview(file)
      return
    }
    if (file) {
      // No waiting before navigator.share: it must run inside the tap
      const done = await shareFile(file)
      if (done === 'unsupported') showPreview(file)
      else trackYearReview(done === 'shared' ? 'share' : 'share_cancel', review.year)
      return
    }
    setState('working')
    try {
      file = await prepare()
      setState(null)
      showPreview(file)
    } catch {
      setState('error')
    }
  }

  return (
    <div className="flex flex-col items-start gap-1">
      <button
        type="button"
        onClick={onClick}
        disabled={state === 'working'}
        className="inline-flex items-center gap-2 bg-secondary text-black font-semibold px-4 py-2 rounded-soft hover:bg-secondary-hover disabled:opacity-60"
      >
        {SHARE_ICON}
        {state === 'working' ? 'Making image…' : 'Share image'}
      </button>
      {state === 'error' && <span className="text-xs text-accent-red">Could not make the image, please try again.</span>}
      {preview && <SharePreview file={preview.file} url={preview.url} filename={filename} year={review.year} onClose={() => setPreview(null)} />}
    </div>
  )
}

export default function YearInReview() {
  const [searchParams, setSearchParams] = useSearchParams()
  const yearParam = searchParams.get('year')
  const [data, setData] = useState(null)
  const [error, setError] = useState(null)
  const [loading, setLoading] = useState(true)
  const { imageFiles } = useAvatarArt()

  useEffect(() => {
    let active = true
    setLoading(true)
    setError(null)
    getMyYearReview(yearParam)
      .then((d) => active && setData(d))
      .catch((e) => {
        if (!active) return
        const closed = e?.status === 404 || e?.data?.error === 'closed' || /closed|opens in December/i.test(e?.message || '')
        setError(closed ? 'Year in Review opens in December and stays up through January. See you then.' : (e?.message || 'Could not load your Year in Review'))
      })
      .finally(() => active && setLoading(false))
    return () => { active = false }
  }, [yearParam])

  const review = data?.review
  const year = review?.year
  usePageTitle(year ? `${year} Year in Review` : 'Year in Review')
  const views = useViewCount('year_review', year ? String(year) : null)

  const topAvatar = review?.avatars?.[0]
  const heroFile = topAvatar ? getAvatarImagePath(topAvatar.name, imageFiles) : null
  const heroArt = heroFile ? sizedImage(`/avatar-images/${heroFile}`, 1200) : null

  const honours = review?.honours
  const honourCount = useMemo(() => {
    if (!review) return 0
    return (honours?.season_honours?.length || 0) + (honours?.avatar_badges?.length || 0)
      + (honours?.top8_finishes?.length || 0) + (review.season_finishes?.length || 0)
  }, [review, honours])

  if (loading && !review) return <Spinner className="py-20" />
  if (error) {
    return <p className="text-center text-text-muted py-16">{error}</p>
  }
  if (!review) return null

  const t = review.totals
  const empty = !t.games
  const streak = review.streaks
  const cal = review.calendar
  const opp = review.opponents
  const oppAv = review.opponent_avatars
  const hours = hoursText(t.minutes_played)

  return (
    <div className="max-w-5xl mx-auto pb-12">
      {/* Hero */}
      <div className="relative overflow-hidden rounded-2xl border border-border bg-bg-surface">
        {heroArt && (
          <>
            {/* Top of the card only (the picture, not its rules text) */}
            <div
              aria-hidden="true"
              className="absolute inset-x-0 top-0 h-[75%] bg-cover opacity-50"
              style={{ backgroundImage: `url('${heroArt}')`, backgroundPosition: '50% 30%' }}
            />
            <div aria-hidden="true" className="absolute inset-0 bg-gradient-to-t from-bg-dark via-bg-dark/80 to-bg-dark/30" />
          </>
        )}
        <div className="relative p-5 sm:p-8" style={{ textShadow: '0 1px 4px rgba(0,0,0,0.8)' }}>
          <div className="flex flex-wrap items-start justify-between gap-3">
            <div>
              <div className="font-display text-6xl sm:text-7xl text-secondary leading-none">{review.year}</div>
              <h1 className="font-display text-3xl sm:text-4xl text-text-primary mt-1">
                Year in Review{!review.complete && <span className="text-text-muted text-2xl"> so far</span>}
              </h1>
              <div className="text-lg text-text-muted mt-1">{review.player?.name}</div>
            </div>
            {data.years?.length > 1 && (
              <label className="text-sm text-text-muted">
                <span className="sr-only">Year</span>
                <select
                  value={review.year}
                  onChange={(e) => setSearchParams({ year: e.target.value }, { replace: true })}
                  className="bg-bg-raised border border-border rounded-soft px-3 py-1.5 text-text-primary"
                >
                  {data.years.map((y) => <option key={y} value={y}>{y}</option>)}
                </select>
              </label>
            )}
          </div>

          {empty ? (
            <p className="mt-8 text-text-muted">
              {review.limited?.games
                ? `No Constructed games in ${review.year}. Your Limited year is below.`
                : `No games yet in ${review.year}. Queue up and this page fills itself in.`}
            </p>
          ) : (
            <>
              <div className="flex flex-wrap gap-x-7 sm:gap-x-12 gap-y-4 mt-8">
                <div>
                  <div className="text-2xl sm:text-5xl font-extrabold whitespace-nowrap text-secondary tabular-nums">{fmt(t.games)}</div>
                  <div className="text-sm text-text-muted mt-1">games</div>
                </div>
                <div>
                  <div className="text-2xl sm:text-5xl font-extrabold whitespace-nowrap text-text-primary tabular-nums">{fmt(t.wins)}-{fmt(t.losses)}</div>
                  <div className="text-sm text-text-muted mt-1">record</div>
                </div>
                <div>
                  <div className="text-2xl sm:text-5xl font-extrabold whitespace-nowrap tabular-nums" style={{ color: getWinRateColor(t.win_rate) }}>
                    {t.win_rate}%
                  </div>
                  <div className="text-sm text-text-muted mt-1">win rate</div>
                </div>
              </div>
              <p className="mt-5 text-text-primary">
                {review.more_games_than_pct != null && review.more_games_than_pct > 0 && (
                  <>You played more games than <strong className="text-secondary">{review.more_games_than_pct}%</strong> of players this year. </>
                )}
                {hours && <>That's about <strong className="text-secondary">{hours}</strong> at the table. </>}
              </p>
              <div className="mt-5 flex flex-wrap items-center gap-4">
                <ShareButton review={review} artUrl={heroArt} />
                <ViewCount count={views} />
              </div>
            </>
          )}
        </div>
      </div>

      {!empty && (
        <>
          <p className="text-xs text-text-muted mt-3">
            Only you can see this page. The share image shows your headline numbers and pet card.
            {!review.complete && ' Updates a few times a day until the year ends.'}
          </p>

          {/* Avatars */}
          {review.avatars?.length > 0 && (
            <Section title="Your Avatars" note={`${review.avatar_count} played`}>
              <div className="grid grid-cols-2 md:grid-cols-3 gap-3">
                {review.avatars.map((a, i) => (
                  <AvatarTile key={a.name} label={i === 0 ? 'Most played' : `#${i + 1}`} entry={a} imageFiles={imageFiles} />
                ))}
              </div>
              {review.best_avatar && review.best_avatar.name !== topAvatar?.name && (
                <p className="mt-3 text-sm text-text-muted">
                  Best win rate: <strong className="text-text-primary">{review.best_avatar.name}</strong>{' '}
                  (<Record r={review.best_avatar} />, {review.best_avatar.games} games).
                </p>
              )}
              {review.elements?.length > 0 && (
                <div className="mt-4 flex flex-wrap gap-2">
                  {review.elements.map((e) => (
                    <span key={e.name} className="inline-flex items-center gap-2 bg-bg-surface border border-border rounded-full px-3 py-1.5 text-sm">
                      {ELEMENT_FILE[e.name] && <img src={`/static/images/elements/${ELEMENT_FILE[e.name]}`} alt="" className="w-4 h-4" />}
                      <span className="text-text-primary font-semibold">{e.name}</span>
                      <span className="text-text-muted">{fmt(e.games)} games · <Record r={e} /></span>
                    </span>
                  ))}
                </div>
              )}
            </Section>
          )}

          {/* Highlights */}
          <Section title="Highlights">
            <div className="grid grid-cols-2 md:grid-cols-4 gap-3">
              <Tile
                label="Longest win streak"
                value={streak?.best_win ? `${streak.best_win}` : null}
                detail={streak?.best_win_start ? `${longDate(streak.best_win_start)} to ${longDate(streak.best_win_end)}` : null}
                gold
              />
              <Tile
                label="Peak Avatar rating"
                value={review.peak_rating ? fmt(review.peak_rating.rating) : null}
                detail={review.peak_rating ? [review.peak_rating.avatar, longDate(review.peak_rating.date)].filter(Boolean).join(' · ') : null}
                gold
              />
              <Tile label="Days you played" value={fmt(cal?.days_played)} detail={cal?.favorite_weekday ? `Favorite day: ${cal.favorite_weekday}` : null} />
              <Tile
                label="Biggest day"
                value={cal?.busiest_day ? `${cal.busiest_day.games} games` : null}
                detail={cal?.busiest_day ? longDate(cal.busiest_day.date) : null}
              />
              <Tile label="Going first" value={review.going_first ? `${review.going_first.win_rate}%` : null} detail={review.going_first ? `${fmt(review.going_first.games)} games` : null} />
              <Tile label="Going second" value={review.going_second ? `${review.going_second.win_rate}%` : null} detail={review.going_second ? `${fmt(review.going_second.games)} games` : null} />
              <Tile label="Voice games" value={t.voice_games ? fmt(t.voice_games) : null} />
              <Tile
                label="Kudos received"
                value={review.kudos?.received ? fmt(review.kudos.received) : null}
                detail={review.kudos?.given ? `You gave ${fmt(review.kudos.given)}` : null}
              />
            </div>
          </Section>

          {/* Months */}
          <Section title="Your year, month by month">
            <MonthChart months={cal?.months} />
          </Section>

          {/* Opponent Avatars (no individual opponents named) */}
          {(oppAv?.most_seen || oppAv?.toughest) && (
            <Section title="Matchups" note={opp?.unique ? `${fmt(opp.unique)} different opponents` : null}>
              <div className="grid grid-cols-2 gap-3">
                <AvatarTile label="Avatar you faced most" entry={oppAv?.most_seen} imageFiles={imageFiles} />
                <AvatarTile label="Toughest matchup" entry={oppAv?.toughest} imageFiles={imageFiles} />
              </div>
            </Section>
          )}

          {/* Pet card: played far more than everyone else plays it (private) */}
          {review.cards?.pet && <PetCard pet={review.cards.pet} />}

          {/* Cards (the player's own, private) */}
          {review.cards?.top?.length > 0 && (
            <Section title="Your most played cards" note="Only you see these">
              <div className="grid grid-cols-3 md:grid-cols-5 gap-2 sm:gap-3">
                {review.cards.top.map((c) => (
                  <Link key={c.name} to={`/card/${encodeURIComponent(c.name)}`} className="block bg-bg-surface border border-border rounded-xl overflow-hidden hover:border-secondary/60">
                    {c.image ? (
                      <img src={cardImageUrl(c.image)} alt={c.name} loading="lazy" className="w-full aspect-[63/88] object-cover" />
                    ) : (
                      <div className="w-full aspect-[63/88] bg-bg-raised" />
                    )}
                    <div className="p-2">
                      <div className="text-sm font-semibold text-text-primary truncate">{c.name}</div>
                      <div className="text-xs text-text-muted">{fmt(c.games)} games · {c.win_rate}% wins</div>
                    </div>
                  </Link>
                ))}
              </div>
              <p className="text-xs text-text-muted mt-2">
                From {fmt(review.cards.games)} Play Sorcery Online games with card data · {fmt(review.cards.unique_cards)} different cards played.
              </p>
            </Section>
          )}

          {/* Seasons */}
          {review.seasons?.length > 0 && (
            <Section title="Seasons">
              <div className="bg-bg-surface border border-border rounded-xl divide-y divide-border">
                {review.seasons.map((s) => {
                  const finish = review.season_finishes?.find((f) => f.season === s.name)
                  return (
                    <div key={s.id} className="flex items-center justify-between gap-3 px-4 py-3">
                      <div className="min-w-0">
                        <div className="font-semibold text-text-primary truncate">{s.name}</div>
                        <div className="text-sm text-text-muted">{fmt(s.games)} ranked games</div>
                      </div>
                      <div className="text-right text-sm">
                        <Record r={s} />
                        {finish && <div className="text-secondary font-semibold">Finished #{finish.rank}</div>}
                      </div>
                    </div>
                  )
                })}
              </div>
            </Section>
          )}

          <LimitedSection limited={review.limited} imageFiles={imageFiles} />

          {/* Honours */}
          {honourCount > 0 && (
            <Section title="Honours this year">
              <ul className="grid grid-cols-1 sm:grid-cols-2 gap-2">
                {honours.season_honours.map((h) => (
                  <li key={h.title} className="bg-bg-surface border border-secondary/40 rounded-xl px-4 py-3 text-text-primary"><span className="text-secondary font-semibold">Season honour</span> · {h.title}</li>
                ))}
                {honours.avatar_badges.map((b) => (
                  <li key={`${b.title}-${b.date}`} className="bg-bg-surface border border-border rounded-xl px-4 py-3 text-text-primary"><span className="text-secondary font-semibold">Event Avatar badge</span> · {b.title}</li>
                ))}
                {honours.top8_finishes.map((f) => (
                  <li key={`${f.title}-${f.date}`} className="bg-bg-surface border border-border rounded-xl px-4 py-3 text-text-primary"><span className="text-secondary font-semibold">Top cut</span> · {f.title}</li>
                ))}
              </ul>
            </Section>
          )}

          {/* Game types */}
          {t.by_type?.length > 1 && (
            <Section title="How you played">
              <div className="flex flex-wrap gap-2">
                {t.by_type.map((g) => (
                  <span key={g.type} className="bg-bg-surface border border-border rounded-full px-3 py-1.5 text-sm">
                    <span className="text-text-primary font-semibold">{g.label}</span>{' '}
                    <span className="text-text-muted">{fmt(g.games)} games · <Record r={g} /></span>
                  </span>
                ))}
              </div>
            </Section>
          )}
        </>
      )}
      {empty && <LimitedSection limited={review.limited} imageFiles={imageFiles} />}
    </div>
  )
}
