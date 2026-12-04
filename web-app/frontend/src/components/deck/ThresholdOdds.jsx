import { useMemo, useState } from 'react'
import { buildThresholdOdds, MAX_TURN, PLAY_STYLES } from '@/utils/thresholdOdds'

const ELEMENT_COLORS = {
  Earth: '#a16207',
  Fire: '#dc2626',
  Water: '#2563eb',
  Air: '#7dd3fc',
}

// Background per chance band, so weak spots jump out.
function cellStyle(p) {
  if (p >= 0.9) return { backgroundColor: 'rgba(22, 163, 74, 0.55)' }
  if (p >= 0.75) return { backgroundColor: 'rgba(202, 138, 4, 0.5)' }
  if (p >= 0.5) return { backgroundColor: 'rgba(234, 88, 12, 0.5)' }
  return { backgroundColor: 'rgba(220, 38, 38, 0.45)' }
}

function pct(p) {
  if (p >= 0.995 && p < 1) return '>99'
  if (p > 0 && p < 0.005) return '<1'
  return String(Math.round(p * 100))
}

function ElementGrid({ data }) {
  const turns = Array.from({ length: MAX_TURN }, (_, i) => i + 1)
  const color = ELEMENT_COLORS[data.element]
  return (
    <div className="min-w-0">
      <div className="flex items-baseline gap-2 mb-1">
        <span className="text-xs font-semibold" style={{ color }}>{data.element}</span>
        <span className="text-[10px] text-text-muted">{data.sources} source{data.sources === 1 ? '' : 's'}</span>
      </div>
      <table className="border-separate text-[10px] tabular-nums" style={{ borderSpacing: 2 }}>
        <thead>
          <tr>
            <th className="text-text-muted font-normal text-right pr-1">Need</th>
            {turns.map((t) => (
              <th key={t} className="text-text-muted font-normal w-8 text-center">T{t}</th>
            ))}
          </tr>
        </thead>
        <tbody>
          {data.rows.map((row) => (
            <tr key={row.need}>
              <th scope="row" className="font-semibold text-right pr-1 whitespace-nowrap" style={{ color }}>
                {row.need}+
              </th>
              {row.probs.map((p, i) => {
                const turn = i + 1
                const first = row.firstTurn === turn
                if (p === 0) {
                  return (
                    <td key={turn} className={`w-8 h-6 text-center rounded text-text-muted bg-bg-elevated ${first ? 'ring-2 ring-secondary' : ''}`}
                      title={`Can't have ${row.need}+ ${data.element} threshold by turn ${turn}${first ? ` (your cheapest ${row.need}-${data.element} card costs ${turn})` : ''}`}>
                      -
                    </td>
                  )
                }
                return (
                  <td
                    key={turn}
                    className={`w-8 h-6 text-center rounded text-white ${first ? 'ring-2 ring-secondary' : ''}`}
                    style={cellStyle(p)}
                    title={`${pct(p)}% to have ${row.need}+ ${data.element} threshold by turn ${turn}${first ? ` (your cheapest ${row.need}-${data.element} card costs ${turn})` : ''}`}
                  >
                    {pct(p)}
                  </td>
                )
              })}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  )
}

export default function ThresholdOdds({ cards, avatarName = '' }) {
  const name = (avatarName || '').toLowerCase()
  const isSeer = name === 'seer'
  const isElementalist = name === 'elementalist'
  const [style, setStyle] = useState(name === 'pathfinder' ? 'pathfinder' : 'midrange')
  const [seerLooks, setSeerLooks] = useState(true)

  const odds = useMemo(
    () => buildThresholdOdds(cards, { avatarName, style, seerLooks: isSeer && seerLooks }),
    [cards, avatarName, style, seerLooks, isSeer],
  )
  const hasSites = (cards || []).some((c) => (c.type || '').toLowerCase() === 'site')

  if (odds.length === 0) return null

  return (
    <div className="min-w-0" data-testid="threshold-odds">
      <div className="flex flex-wrap items-center gap-x-3 gap-y-1 mb-2">
        <div className="text-xs text-text-muted font-semibold uppercase tracking-wider">Threshold Odds</div>
        <div className="inline-flex rounded border border-border overflow-hidden text-[10px]">
          {Object.entries(PLAY_STYLES).map(([key, ps]) => (
            <button
              key={key}
              type="button"
              onClick={() => setStyle(key)}
              className={`px-2 py-0.5 ${style === key ? 'bg-secondary text-black font-semibold' : 'bg-bg-elevated text-text-muted hover:text-text'}`}
            >
              {ps.label}
            </button>
          ))}
        </div>
        {isSeer && (
          <label className="flex items-center gap-1 text-[10px] text-text-muted">
            <input type="checkbox" checked={seerLooks} onChange={(e) => setSeerLooks(e.target.checked)} />
            Seer looks at the atlas every other turn
          </label>
        )}
      </div>

      {!hasSites ? (
        <p className="text-xs text-text-muted">Add sites to see your odds.</p>
      ) : (
        <div className="overflow-x-auto">
          <div className="flex flex-wrap gap-x-6 gap-y-3">
            {odds.map((o) => <ElementGrid key={o.element} data={o} />)}
          </div>
        </div>
      )}

      <div className="flex flex-wrap items-center gap-x-3 gap-y-1 mt-2 text-[10px] text-text-muted">
        <span className="flex items-center gap-1"><span className="w-3 h-3 rounded-sm inline-block" style={cellStyle(0.95)} />90%+</span>
        <span className="flex items-center gap-1"><span className="w-3 h-3 rounded-sm inline-block" style={cellStyle(0.8)} />75-89%</span>
        <span className="flex items-center gap-1"><span className="w-3 h-3 rounded-sm inline-block" style={cellStyle(0.6)} />50-74%</span>
        <span className="flex items-center gap-1"><span className="w-3 h-3 rounded-sm inline-block" style={cellStyle(0.2)} />under 50%</span>
        <span className="flex items-center gap-1"><span className="w-3 h-3 rounded-sm inline-block ring-2 ring-secondary" />cheapest card at that need</span>
      </div>
      <p className="mt-1 text-[10px] text-text-muted max-w-xl leading-snug">
        Chance your sites give at least that much threshold by each turn, on the play, counting one site played per turn.
        Sites seen per turn (mulligans included) follow the {PLAY_STYLES[style].label.toLowerCase()} assumptions from{' '}
        <a href="https://scourgealters.wixsite.com/blog/post/deckbuilder-s-toolkit-building-reliable-decks-in-sorcery-contested-realm" target="_blank" rel="noopener noreferrer" className="underline hover:text-text">Kyle Blankenship&apos;s Deckbuilder&apos;s Toolkit</a>.
        Valley of Delight counts for any element; Annual Fair and Mirror Realm are not counted.
        {isElementalist && ' Elementalist adds one of each element.'}
      </p>
    </div>
  )
}
