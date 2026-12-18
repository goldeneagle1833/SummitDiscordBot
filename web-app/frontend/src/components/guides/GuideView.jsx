import { Link } from 'react-router-dom'
import { cardImageUrl } from '@/api/articles'

// Same order and wording as services/deck_guides.py (and Bruce's Word template)
export const GUIDE_SECTIONS = [
  { key: 'summary', heading: 'Deck Summary', hint: "The deck's overall purpose, win condition, and strongest phase of the game.", max_cards: 0 },
  { key: 'avatar', heading: 'Your Avatar', hint: "The Avatar's ability, role, and synergy with the game plan.", max_cards: 0 },
  { key: 'spells', heading: 'Key Spells', hint: 'Core spells, their roles, and when to play them.', max_cards: 8 },
  { key: 'sites', heading: 'Key Sites', hint: 'Threshold needs, site sequencing, and spell synergies.', max_cards: 8 },
  { key: 'early', heading: 'Early Game (Turns 1-4)', hint: 'Opening hand, site development, early pressure or defense.', max_cards: 4 },
  { key: 'mid', heading: 'Mid Game (Turns 5-8)', hint: 'Power spikes, resource management, and key combinations.', max_cards: 4 },
  { key: 'late', heading: 'Late Game (Turns 9+)', hint: 'Finishers, inevitability, and closing out the game.', max_cards: 4 },
  { key: 'collection', heading: 'Collection', hint: 'Collection choices, when to bring them in, and what to replace.', max_cards: 6 },
]
export const GUIDE_STYLES = ['Aggro', 'Control', 'Midrange', 'Combo', 'Other']

const STYLE_COLORS = {
  Aggro: 'bg-red-500/15 text-red-300 border-red-500/40',
  Control: 'bg-sky-500/15 text-sky-300 border-sky-500/40',
  Midrange: 'bg-emerald-500/15 text-emerald-300 border-emerald-500/40',
  Combo: 'bg-purple-500/15 text-purple-300 border-purple-500/40',
  Other: 'bg-bg-elevated text-text-muted border-border',
}

export function StyleChip({ style }) {
  if (!style) return null
  return (
    <span className={`inline-flex items-center px-2 py-0.5 rounded border text-xs font-semibold ${STYLE_COLORS[style] || STYLE_COLORS.Other}`}>
      {style}
    </span>
  )
}

/** Plain note text: line breaks kept, [[Card Name]] links to the card page. */
export function GuideNote({ text }) {
  if (!text) return null
  const parts = String(text).split(/(\[\[[^[\]\n|]{1,60}\]\])/g)
  return (
    <p className="whitespace-pre-line text-sm leading-relaxed text-text break-words">
      {parts.map((p, i) => {
        const m = p.match(/^\[\[(.+)\]\]$/)
        return m
          ? <Link key={i} to={`/card/${encodeURIComponent(m[1])}`} className="text-secondary hover:underline">{m[1]}</Link>
          : <span key={i}>{p}</span>
      })}
    </p>
  )
}

function CardRow({ cards }) {
  if (!cards?.length) return null
  return (
    <div className="flex gap-2 overflow-x-auto pb-1 -mx-1 px-1">
      {cards.map((c) => (
        <Link
          key={c.name}
          to={`/card/${encodeURIComponent(c.name)}`}
          title={c.name}
          className="shrink-0 group"
        >
          <img
            src={cardImageUrl(c.image)}
            alt={c.name}
            loading="lazy"
            className="h-32 sm:h-40 w-auto rounded-md border border-border bg-bg-elevated group-hover:border-secondary/70 transition-colors"
          />
        </Link>
      ))}
    </div>
  )
}

function AvatarChips({ names, tone }) {
  if (!names?.length) return <p className="text-xs text-text-muted">None picked</p>
  const cls = tone === 'good'
    ? 'border-accent-green/40 bg-accent-green/10 text-green-300 hover:border-accent-green'
    : 'border-red-500/40 bg-red-500/10 text-red-300 hover:border-red-500'
  return (
    <div className="flex flex-wrap gap-2">
      {names.map((n) => (
        <Link key={n} to={`/avatar/${encodeURIComponent(n)}`} className={`px-2.5 py-1 rounded-full border text-sm transition-colors ${cls}`}>
          {n}
        </Link>
      ))}
    </div>
  )
}

/** A deck guide laid out like the guide template: numbered sections,
 *  card art strips and the author's strong / weak matchups. */
export default function GuideView({ guide }) {
  if (!guide) return null
  const sections = GUIDE_SECTIONS.filter((s) => {
    const sec = guide.sections?.[s.key]
    return sec && (sec.note || sec.cards?.length)
  })
  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center gap-2 text-sm">
        <span className="text-text-muted">Avatar:</span>
        <Link to={`/avatar/${encodeURIComponent(guide.avatar)}`} className="font-semibold text-secondary hover:underline">{guide.avatar}</Link>
        {guide.style && <><span className="text-text-muted ml-2">Style:</span><StyleChip style={guide.style} /></>}
      </div>
      {sections.map((s) => {
        const sec = guide.sections[s.key]
        const n = GUIDE_SECTIONS.findIndex((x) => x.key === s.key) + 1
        return (
          <section key={s.key} className="rounded-lg border border-border bg-bg-surface overflow-hidden">
            <header className="px-4 py-2.5 border-b border-border bg-bg-elevated/40">
              <h3 className="font-display text-lg text-text-primary">
                <span className="text-secondary mr-1.5">{n} /</span>{s.heading}
              </h3>
            </header>
            <div className="p-4 space-y-3">
              <CardRow cards={sec.cards} />
              <GuideNote text={sec.note} />
            </div>
          </section>
        )
      })}
      {(guide.strong?.length > 0 || guide.weak?.length > 0) && (
        <section className="grid grid-cols-1 sm:grid-cols-2 gap-3">
          <div className="rounded-lg border border-border bg-bg-surface p-4">
            <h3 className="text-xs font-bold uppercase tracking-wider text-green-300 mb-2">Strong against</h3>
            <AvatarChips names={guide.strong} tone="good" />
          </div>
          <div className="rounded-lg border border-border bg-bg-surface p-4">
            <h3 className="text-xs font-bold uppercase tracking-wider text-red-300 mb-2">Weak against</h3>
            <AvatarChips names={guide.weak} tone="bad" />
          </div>
        </section>
      )}
    </div>
  )
}
