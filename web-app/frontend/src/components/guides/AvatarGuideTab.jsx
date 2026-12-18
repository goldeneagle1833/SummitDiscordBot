import { useEffect, useState } from 'react'
import { Link } from 'react-router-dom'
import { get } from '@/api/client'
import {
  cardImageUrl, featureGuide, formatArticleDate, getAvatarGuideCards, getAvatarGuides,
} from '@/api/articles'
import { ArticleCard, AuthorChip } from '@/components/articles/ArticleBits'
import Spinner from '@/components/ui/Spinner'
import GuideView, { StyleChip } from './GuideView'

const MATCHUP_SHOW = 4

function wrClass(wr) {
  if (wr >= 55) return 'text-green-400'
  if (wr > 50) return 'text-green-300'
  if (wr >= 45) return 'text-red-300'
  return 'text-red-400'
}

function MatchupList({ rows, empty }) {
  if (!rows.length) return <p className="text-xs text-text-muted">{empty}</p>
  return (
    <ul className="space-y-1.5">
      {rows.map((m) => (
        <li key={m.opponent} className="flex items-center justify-between gap-2 text-sm">
          <Link to={`/avatar/${encodeURIComponent(m.opponent)}?tab=guide`} className="truncate hover:text-secondary">{m.opponent}</Link>
          <span className="shrink-0 tabular-nums">
            <span className={`font-bold ${wrClass(m.win_rate)}`}>{m.win_rate}%</span>
            <span className="text-xs text-text-muted ml-1.5">{m.total} games</span>
          </span>
        </li>
      ))}
    </ul>
  )
}

function KeyCards({ title, cards }) {
  return (
    <div>
      <h4 className="text-xs font-bold uppercase tracking-wider text-text-muted mb-2">{title}</h4>
      {cards.length ? (
        <div className="flex gap-2 overflow-x-auto pb-1 -mx-1 px-1">
          {cards.map((c) => (
            <Link key={c.name} to={`/card/${encodeURIComponent(c.name)}`} className="shrink-0 w-[92px] sm:w-[104px] group" title={c.name}>
              <div className="h-[128px] sm:h-[145px] flex items-center justify-center rounded-md border border-border bg-bg-elevated overflow-hidden group-hover:border-secondary/70 transition-colors">
                {c.image
                  ? <img src={cardImageUrl(c.image)} alt={c.name} loading="lazy" className="max-h-full max-w-full object-contain" />
                  : <span className="text-[11px] text-center px-1 text-text-muted">{c.name}</span>}
              </div>
              <div className="mt-1 text-[11px] leading-tight">
                <div className="truncate text-text">{c.name}</div>
                <div className="text-text-muted">In {Math.round(c.play_rate)}% · <span className={wrClass(c.win_rate)}>{c.win_rate}% WR</span></div>
              </div>
            </Link>
          ))}
        </div>
      ) : (
        <p className="text-xs text-text-muted">Not enough games yet.</p>
      )}
    </div>
  )
}

function SummitNumbers({ avatarName }) {
  const [cards, setCards] = useState(null)
  const [matchups, setMatchups] = useState(null)

  useEffect(() => {
    setCards(null)
    setMatchups(null)
    getAvatarGuideCards(avatarName).then(setCards).catch(() => setCards({ spells: [], sites: [] }))
    get(`/api/avatar/${encodeURIComponent(avatarName)}/matchups?source=discord`)
      .then((d) => setMatchups(d.matchups || []))
      .catch(() => setMatchups([]))
  }, [avatarName])

  const strong = (matchups || []).filter((m) => m.win_rate > 50)
    .sort((a, b) => b.win_rate - a.win_rate).slice(0, MATCHUP_SHOW)
  const weak = (matchups || []).filter((m) => m.win_rate < 50)
    .sort((a, b) => a.win_rate - b.win_rate).slice(0, MATCHUP_SHOW)

  return (
    <div className="rounded-lg border border-border bg-bg-surface p-4 space-y-5">
      <div>
        <h3 className="text-lg font-semibold">From Summit games</h3>
        <p className="text-xs text-text-muted">
          Totals from ranked games, never a single player's deck.
          {cards?.through && ` Cards: ${cards.games?.toLocaleString() || 0} games from ${formatArticleDate(`${cards.from}T12:00:00`)} to ${formatArticleDate(`${cards.through}T12:00:00`)}.`}
        </p>
      </div>
      {matchups === null ? <Spinner className="py-4" /> : (
        <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
          <div className="rounded-md border border-accent-green/30 bg-accent-green/5 p-3">
            <h4 className="text-xs font-bold uppercase tracking-wider text-green-300 mb-2">Strong against</h4>
            <MatchupList rows={strong} empty="No winning matchups with 10+ games yet." />
          </div>
          <div className="rounded-md border border-red-500/30 bg-red-500/5 p-3">
            <h4 className="text-xs font-bold uppercase tracking-wider text-red-300 mb-2">Weak against</h4>
            <MatchupList rows={weak} empty="No losing matchups with 10+ games yet." />
          </div>
        </div>
      )}
      {cards === null ? <Spinner className="py-4" /> : cards.building ? (
        <p className="text-xs text-text-muted">Card numbers are being worked out. Check back in a minute.</p>
      ) : (
        <div className="space-y-4">
          <KeyCards title="Most played spells" cards={cards.spells || []} />
          <KeyCards title="Most played sites" cards={cards.sites || []} />
        </div>
      )}
    </div>
  )
}

function FeaturedGuide({ article, canFeature, onUnfeature }) {
  const path = `/articles/${article.id}-${article.slug}`
  return (
    <div className="rounded-lg border border-secondary/40 bg-secondary/5 p-4 space-y-4">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div className="min-w-0">
          <div className="flex flex-wrap items-center gap-2 mb-1">
            <span className="text-xs font-bold uppercase tracking-wider text-secondary">
              {article.guide_featured ? 'Featured guide' : 'Top guide'}
            </span>
            <StyleChip style={article.guide?.style} />
          </div>
          <Link to={path} className="text-2xl font-display text-text-primary hover:text-secondary break-words">{article.title}</Link>
          <p className="text-sm text-text-muted mt-1 break-words">{article.summary}</p>
          <div className="mt-2 flex flex-wrap items-center gap-x-3 gap-y-1 text-xs text-text-muted">
            <AuthorChip article={article} />
            <span>{formatArticleDate(article.published_at)}</span>
            {article.view_count > 0 && <span>{article.view_count.toLocaleString()} reads</span>}
          </div>
        </div>
        <div className="flex gap-2 shrink-0">
          {canFeature && article.guide_featured ? (
            <button type="button" onClick={onUnfeature} className="px-3 py-1.5 text-xs rounded border border-border hover:border-secondary">Unfeature</button>
          ) : null}
          <Link to={path} className="px-3 py-1.5 text-sm rounded bg-brand-blue text-white hover:bg-brand-blue-light">Open guide</Link>
        </div>
      </div>
      <GuideView guide={article.guide} />
    </div>
  )
}

/** Guide tab on an Avatar page: our own numbers, the featured player guide
 *  and the rest of the published guides for this Avatar. */
export default function AvatarGuideTab({ avatarName }) {
  const [data, setData] = useState(null)
  const [busy, setBusy] = useState(null)

  const load = () => getAvatarGuides(avatarName).then(setData).catch(() => setData({ featured: null, guides: [] }))
  useEffect(() => { setData(null); load() }, [avatarName]) // eslint-disable-line react-hooks/exhaustive-deps

  const setFeatured = async (id, featured) => {
    setBusy(id)
    try { await featureGuide(id, featured); await load() } finally { setBusy(null) }
  }

  const writeLink = `/articles/new?guide=${encodeURIComponent(avatarName)}`

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h3 className="text-lg font-semibold">Deck guides</h3>
          <p className="text-xs text-text-muted">Written by players, checked by a reviewer before they show here.</p>
        </div>
        <Link to={writeLink} className="px-4 py-2 rounded-soft bg-brand-blue text-white hover:bg-brand-blue-light text-sm font-medium">
          Write a {avatarName} guide
        </Link>
      </div>

      <SummitNumbers avatarName={avatarName} />

      {data === null ? <Spinner className="py-8" /> : data.featured ? (
        <FeaturedGuide
          article={data.featured}
          canFeature={data.can_feature}
          onUnfeature={() => setFeatured(data.featured.id, false)}
        />
      ) : (
        <div className="rounded-lg border border-dashed border-border p-6 text-center">
          <p className="text-text">No {avatarName} guides yet.</p>
          <p className="text-sm text-text-muted mt-1">Know this Avatar well? Write the first one with the guide template.</p>
          <Link to={writeLink} className="inline-block mt-3 text-secondary hover:underline text-sm">Write a guide</Link>
        </div>
      )}

      {data?.guides?.length > 0 && (
        <section>
          <h3 className="text-xs font-bold text-text-muted uppercase tracking-wider mb-3">More {avatarName} guides</h3>
          <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
            {data.guides.map((g) => (
              <div key={g.id} className="space-y-1">
                <ArticleCard article={g} />
                {data.can_feature && (
                  <button
                    type="button"
                    disabled={busy === g.id}
                    onClick={() => setFeatured(g.id, true)}
                    className="text-xs text-secondary hover:underline disabled:opacity-40"
                  >
                    Make this the featured guide
                  </button>
                )}
              </div>
            ))}
          </div>
        </section>
      )}
    </div>
  )
}
