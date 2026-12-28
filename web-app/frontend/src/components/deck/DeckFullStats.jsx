/*
 * Full deck stats (moved from the old Deck Visualizer page): type / element /
 * rarity bars, mana curve, curve by type, power curve, threshold demand,
 * threshold odds, keywords and subtypes.
 *
 * narrow: one column, for the deck page's left bar.
 * bare: details only (no number row or Hide / Show Details toggle).
 */
import { useMemo, useState } from 'react'
import ThresholdOdds from '@/components/deck/ThresholdOdds'

const CARD_TYPE_ORDER = ['Avatar', 'Minion', 'Magic', 'Artifact', 'Aura', 'Site']
const ELEMENTS = ['Air', 'Earth', 'Fire', 'Water']
const RARITIES = ['Ordinary', 'Exceptional', 'Elite', 'Unique']

const TYPE_COLORS = {
  Avatar: '#f59e0b',
  Minion: '#ef4444',
  Magic: '#3b82f6',
  Artifact: '#a855f7',
  Aura: '#eab308',
  Site: '#22c55e',
}

const ELEMENT_COLORS = {
  Earth: '#a16207',
  Fire: '#dc2626',
  Water: '#2563eb',
  Air: '#7dd3fc',
}

const RARITY_COLORS = {
  Ordinary: '#9ca3af',
  Exceptional: '#22c55e',
  Elite: '#3b82f6',
  Unique: '#eab308',
}

function getCardType(card) {
  const type = (card.type || '').toLowerCase()
  if (type.includes('avatar')) return 'Avatar'
  if (type.includes('minion')) return 'Minion'
  if (type.includes('magic')) return 'Magic'
  if (type.includes('artifact')) return 'Artifact'
  if (type.includes('aura')) return 'Aura'
  if (type.includes('site')) return 'Site'
  return 'Other'
}

function getManaCost(card) {
  return card.cost ?? card.threshold ?? card.mana_cost ?? 0
}

function getCardElements(card) {
  const el = card.elements || 'None'
  if (el === 'None' || !el) return []
  return el.split(',').map((e) => e.trim()).filter(Boolean)
}

function ManaCurve({ cards }) {
  const curve = useMemo(() => {
    const buckets = {}
    cards.forEach((card) => {
      if (getCardType(card) === 'Site' || getCardType(card) === 'Avatar') return
      const cost = getManaCost(card)
      const qty = card.quantity || card.qty || 1
      buckets[cost] = (buckets[cost] || 0) + qty
    })
    const keys = Object.keys(buckets).map(Number).sort((a, b) => a - b)
    if (!keys.length) return []
    const min = keys[0]
    const max = keys[keys.length - 1]
    const result = []
    for (let i = min; i <= max; i++) {
      result.push({ cost: i, count: buckets[i] || 0 })
    }
    return result
  }, [cards])

  if (!curve.length) return null
  const maxCount = Math.max(...curve.map((c) => c.count), 1)

  const W = 280
  const H = 90
  const PAD_L = 4
  const PAD_R = 4
  const PAD_T = 14
  const PAD_B = 16
  const graphH = H - PAD_T - PAD_B
  const n = curve.length
  const barW = Math.min(24, (W - PAD_L - PAD_R) / n - 2)
  const gap = n > 1 ? ((W - PAD_L - PAD_R) - barW * n) / (n - 1) : 0

  return (
    <svg viewBox={`0 0 ${W} ${H}`} className="w-full max-w-xs" preserveAspectRatio="xMidYMid meet">
      {curve.map(({ cost, count }, i) => {
        const barH = maxCount > 0 ? (count / maxCount) * graphH : 0
        const x = PAD_L + i * (barW + gap)
        const y = PAD_T + graphH - barH
        return (
          <g key={cost}>
            <rect
              x={x} y={y} width={barW} height={Math.max(barH, 1)}
              rx={2}
              fill="currentColor" className="text-secondary/60"
            />
            {count > 0 && (
              <text x={x + barW / 2} y={y - 3} textAnchor="middle" className="fill-text-muted" style={{ fontSize: '9px' }}>
                {count}
              </text>
            )}
            <text x={x + barW / 2} y={H - 2} textAnchor="middle" className="fill-text-muted" style={{ fontSize: '9px' }}>
              {cost}
            </text>
          </g>
        )
      })}
    </svg>
  )
}

// ─── Deck Stats Summary ──────────────────────────────────────────────────────

/* ---- Horizontal Bar Chart (for keywords, subtypes, etc.) ---- */
function HorizontalBarChart({ entries, maxCount, color = 'text-secondary' }) {
  if (!entries.length) return null
  return (
    <div className="space-y-1">
      {entries.map(({ label, count }) => (
        <div key={label} className="flex items-center gap-2 text-xs">
          <span className="w-24 text-text-muted truncate text-right shrink-0">{label}</span>
          <div className="flex-1 h-4 bg-bg-elevated rounded overflow-hidden">
            <div
              className={`h-full ${color} rounded`}
              style={{ width: `${maxCount > 0 ? (count / maxCount) * 100 : 0}%`, backgroundColor: 'currentColor', opacity: 0.6 }}
            />
          </div>
          <span className="w-6 text-text-muted text-right shrink-0">{count}</span>
        </div>
      ))}
    </div>
  )
}

/* ---- Stacked Mana Curve (type by cost) ---- */
function StackedManaCurve({ cards }) {
  const data = useMemo(() => {
    const buckets = {} // { cost: { Minion: n, Magic: n, ... } }
    cards.forEach((card) => {
      const type = getCardType(card)
      if (type === 'Site' || type === 'Avatar') return
      const cost = getManaCost(card)
      const qty = card.quantity || card.qty || 1
      if (!buckets[cost]) buckets[cost] = {}
      buckets[cost][type] = (buckets[cost][type] || 0) + qty
    })
    const costs = Object.keys(buckets).map(Number).sort((a, b) => a - b)
    if (!costs.length) return null
    const min = costs[0]
    const max = costs[costs.length - 1]
    const entries = []
    let maxTotal = 0
    for (let c = min; c <= max; c++) {
      const types = buckets[c] || {}
      const total = Object.values(types).reduce((s, v) => s + v, 0)
      if (total > maxTotal) maxTotal = total
      entries.push({ cost: c, types, total })
    }
    return { entries, maxTotal }
  }, [cards])

  if (!data || !data.entries.length) return null
  const { entries, maxTotal } = data
  const TYPES_SHOWN = ['Minion', 'Magic', 'Artifact', 'Aura']

  const W = 280
  const H = 90
  const PAD_L = 4
  const PAD_R = 4
  const PAD_T = 6
  const PAD_B = 16
  const graphH = H - PAD_T - PAD_B
  const n = entries.length
  const barW = Math.min(24, (W - PAD_L - PAD_R) / n - 2)
  const gap = n > 1 ? ((W - PAD_L - PAD_R) - barW * n) / (n - 1) : 0

  return (
    <svg viewBox={`0 0 ${W} ${H}`} className="w-full max-w-xs" preserveAspectRatio="xMidYMid meet">
      {entries.map(({ cost, types }, i) => {
        const x = PAD_L + i * (barW + gap)
        let yOffset = PAD_T + graphH
        return (
          <g key={cost}>
            {TYPES_SHOWN.map((type) => {
              const count = types[type] || 0
              if (!count) return null
              const segH = maxTotal > 0 ? (count / maxTotal) * graphH : 0
              yOffset -= segH
              return (
                <rect key={type} x={x} y={yOffset} width={barW} height={Math.max(segH, 0.5)} rx={1}
                  fill={TYPE_COLORS[type]} opacity={0.7} />
              )
            })}
            <text x={x + barW / 2} y={H - 2} textAnchor="middle" className="fill-text-muted" style={{ fontSize: '9px' }}>
              {cost}
            </text>
          </g>
        )
      })}
    </svg>
  )
}

/* ---- Power Curve: avg attack & defense at each mana cost ---- */
function PowerCurve({ cards }) {
  const data = useMemo(() => {
    // Bucket minions by mana cost, tracking total atk/def/count
    const buckets = {}
    cards.forEach((card) => {
      if (getCardType(card) !== 'Minion') return
      if (card.attack == null || card.defence == null) return
      const cost = getManaCost(card)
      const qty = card.quantity || card.qty || 1
      if (!buckets[cost]) buckets[cost] = { totalAtk: 0, totalDef: 0, count: 0 }
      buckets[cost].totalAtk += card.attack * qty
      buckets[cost].totalDef += card.defence * qty
      buckets[cost].count += qty
    })
    const costs = Object.keys(buckets).map(Number).sort((a, b) => a - b)
    if (!costs.length) return null
    const entries = costs.map((cost) => {
      const b = buckets[cost]
      return {
        cost,
        avgAtk: +(b.totalAtk / b.count).toFixed(1),
        avgDef: +(b.totalDef / b.count).toFixed(1),
        count: b.count,
      }
    })
    const maxStat = Math.max(...entries.map((e) => Math.max(e.avgAtk, e.avgDef)), 1)
    return { entries, maxStat }
  }, [cards])

  if (!data) return null
  const { entries, maxStat } = data

  const W = 280
  const H = 100
  const PAD_L = 24
  const PAD_R = 10
  const PAD_T = 12
  const PAD_B = 22
  const graphW = W - PAD_L - PAD_R
  const graphH = H - PAD_T - PAD_B
  const n = entries.length
  const xStep = n > 1 ? graphW / (n - 1) : 0

  const atkPoints = entries.map((e, i) => ({
    x: PAD_L + i * xStep,
    y: PAD_T + graphH - (e.avgAtk / maxStat) * graphH,
    val: e.avgAtk,
  }))
  const defPoints = entries.map((e, i) => ({
    x: PAD_L + i * xStep,
    y: PAD_T + graphH - (e.avgDef / maxStat) * graphH,
    val: e.avgDef,
  }))

  const atkPath = atkPoints.map((p, i) => `${i === 0 ? 'M' : 'L'}${p.x},${p.y}`).join(' ')
  const defPath = defPoints.map((p, i) => `${i === 0 ? 'M' : 'L'}${p.x},${p.y}`).join(' ')

  return (
    <div>
      <svg viewBox={`0 0 ${W} ${H}`} className="w-full max-w-xs" preserveAspectRatio="xMidYMid meet">
        {/* Y-axis grid */}
        {[0, 0.5, 1].map((frac) => {
          const y = PAD_T + graphH * (1 - frac)
          const val = (maxStat * frac).toFixed(0)
          return (
            <g key={frac}>
              <line x1={PAD_L} x2={W - PAD_R} y1={y} y2={y} stroke="currentColor" className="text-border" strokeWidth="0.5" />
              <text x={PAD_L - 4} y={y + 3} textAnchor="end" className="fill-text-muted" style={{ fontSize: '8px' }}>{val}</text>
            </g>
          )
        })}
        {/* Attack line */}
        <path d={atkPath} fill="none" stroke="#ef4444" strokeWidth="2" strokeLinejoin="round" strokeLinecap="round" />
        {/* Defense line */}
        <path d={defPath} fill="none" stroke="#3b82f6" strokeWidth="2" strokeLinejoin="round" strokeLinecap="round" strokeDasharray="4 2" />
        {/* Dots + labels */}
        {atkPoints.map((p, i) => (
          <g key={`a${i}`}>
            <circle cx={p.x} cy={p.y} r="3" fill="#ef4444" />
            <text x={p.x} y={p.y - 6} textAnchor="middle" fill="#ef4444" style={{ fontSize: '8px', fontWeight: 600 }}>{p.val}</text>
          </g>
        ))}
        {defPoints.map((p, i) => (
          <g key={`d${i}`}>
            <circle cx={p.x} cy={p.y} r="3" fill="#3b82f6" />
            {/* Offset defense label to avoid overlap with attack */}
            <text x={p.x} y={p.y + 12} textAnchor="middle" fill="#3b82f6" style={{ fontSize: '8px', fontWeight: 600 }}>{p.val}</text>
          </g>
        ))}
        {/* X-axis: mana cost labels + minion count */}
        {entries.map((e, i) => (
          <g key={`x${i}`}>
            <text x={PAD_L + i * xStep} y={H - 10} textAnchor="middle" className="fill-text-muted" style={{ fontSize: '9px' }}>{e.cost}</text>
            <text x={PAD_L + i * xStep} y={H - 1} textAnchor="middle" className="fill-text-muted" style={{ fontSize: '7px' }}>({e.count})</text>
          </g>
        ))}
      </svg>
      <div className="flex gap-3 mt-1 text-[10px]">
        <span className="flex items-center gap-1"><span className="w-3 h-0.5 bg-[#ef4444] rounded inline-block" /> Avg Attack</span>
        <span className="flex items-center gap-1"><span className="w-3 h-0.5 bg-[#3b82f6] rounded inline-block border-dashed" style={{ borderTop: '1px dashed #3b82f6', height: 0, backgroundColor: 'transparent' }} /> Avg Defense</span>
        <span className="text-text-muted">(n) = minion count</span>
      </div>
    </div>
  )
}

/* ---- Threshold Demand ---- */
function ThresholdDemand({ cards }) {
  // For each element, count how many cards require threshold 1, 2, 3, etc. (exclude sites)
  const { elements, maxThreshold, maxCount } = useMemo(() => {
    // buckets[Element][thresholdLevel] = card count
    const buckets = { Air: {}, Earth: {}, Fire: {}, Water: {} }
    cards.forEach((card) => {
      if ((card.type || '').toLowerCase() === 'site') return
      const t = card.thresholds || {}
      const qty = card.quantity || card.qty || 1
      Object.entries(t).forEach(([el, val]) => {
        if (val > 0) {
          const key = el.charAt(0).toUpperCase() + el.slice(1)
          if (buckets[key]) buckets[key][val] = (buckets[key][val] || 0) + qty
        }
      })
    })
    let maxT = 0
    let maxC = 0
    const els = []
    for (const [el, b] of Object.entries(buckets)) {
      const keys = Object.keys(b).map(Number)
      if (keys.length === 0) continue
      els.push({ el, buckets: b })
      maxT = Math.max(maxT, ...keys)
      maxC = Math.max(maxC, ...Object.values(b))
    }
    return { elements: els, maxThreshold: maxT, maxCount: maxC }
  }, [cards])

  if (elements.length === 0) return null

  const thresholds = Array.from({ length: maxThreshold }, (_, i) => i + 1)
  const opacities = [1, 0.7, 0.45, 0.3]

  // Vertical bar chart: each element is a group, sub-bars per threshold level
  const padTop = 10
  const padBottom = 30 // x-axis labels
  const padLeft = 30   // y-axis count labels
  const padRight = 10
  const chartH = 120
  const groupW = elements.length * thresholds.length * 14 + (elements.length - 1) * 16
  const W = padLeft + groupW + padRight
  const H = padTop + chartH + padBottom

  // Y-axis gridlines
  const yTicks = []
  const step = maxCount <= 5 ? 1 : maxCount <= 15 ? 2 : 5
  for (let v = 0; v <= maxCount; v += step) yTicks.push(v)
  if (yTicks[yTicks.length - 1] < maxCount) yTicks.push(maxCount)

  const yScale = (v) => padTop + chartH - (v / maxCount) * chartH

  // Bar layout
  const barW = 12
  const barGapInGroup = 2
  const groupGap = 16

  return (
    <svg width={W} height={H} className="block">
      {/* Y-axis gridlines */}
      {yTicks.map((v) => (
        <g key={v}>
          <line x1={padLeft} x2={W - padRight} y1={yScale(v)} y2={yScale(v)}
            stroke="currentColor" className="text-border" strokeWidth={1} strokeDasharray="3 3" />
          <text x={padLeft - 4} y={yScale(v)} textAnchor="end" dominantBaseline="middle"
            fill="currentColor" className="text-text-muted" fontSize={9}>
            {v}
          </text>
        </g>
      ))}
      {/* Bars */}
      {elements.map((e, gi) => {
        const groupX = padLeft + gi * (thresholds.length * (barW + barGapInGroup) + groupGap)
        return (
          <g key={e.el}>
            {thresholds.map((t, ti) => {
              const count = e.buckets[t] || 0
              const x = groupX + ti * (barW + barGapInGroup)
              const bh = maxCount > 0 ? (count / maxCount) * chartH : 0
              return (
                <g key={t}>
                  {bh > 0 && (
                    <rect x={x} y={yScale(count)} width={barW} height={bh} rx={2}
                      fill={ELEMENT_COLORS[e.el]} opacity={opacities[Math.min(ti, opacities.length - 1)]} />
                  )}
                  {count > 0 && (
                    <text x={x + barW / 2} y={yScale(count) - 3} textAnchor="middle"
                      fill="currentColor" className="text-text-muted" fontSize={9}>
                      {count}
                    </text>
                  )}
                  {/* Threshold number below bar */}
                  <text x={x + barW / 2} y={padTop + chartH + 12} textAnchor="middle"
                    fill="currentColor" className="text-text-muted" fontSize={9}>
                    {t}
                  </text>
                </g>
              )
            })}
            {/* Element label below group */}
            <text x={groupX + (thresholds.length * (barW + barGapInGroup) - barGapInGroup) / 2}
              y={padTop + chartH + 24} textAnchor="middle"
              fill={ELEMENT_COLORS[e.el]} fontSize={10} fontWeight={600}>
              {e.el}
            </text>
          </g>
        )
      })}
    </svg>
  )
}

export default function DeckFullStats({ cards, avatarName = '', narrow = false, bare = false }) {
  const wide = (cls) => (narrow ? '' : cls)
  const stats = useMemo(() => {
    const total = cards.reduce((s, c) => s + (c.quantity || c.qty || 1), 0)
    const typeCounts = {}
    const elementCounts = {}
    const rarityCounts = {}
    let rarityTotal = 0
    const keywordCounts = {}
    const subtypeCounts = {}
    let totalMana = 0, manaCards = 0
    let totalAtk = 0, totalDef = 0, minionCount = 0

    // Known Sorcery keywords to extract from rules text
    const KEYWORDS = [
      'Airborne', 'Burrow', 'Charge', 'Deathtouch', 'Disable', 'Durable',
      'Genesis', 'Guard', 'Immobile', 'Landbound', 'Lethal', 'Lifetap',
      'Movement', 'Projectile', 'Ranged', 'Reach', 'Reinforce', 'Scout',
      'Stealth', 'Submerge', 'Trample', 'Unique', 'Voidwalk', 'Wither',
    ]

    cards.forEach((card) => {
      const qty = card.quantity || card.qty || 1
      const type = getCardType(card)
      typeCounts[type] = (typeCounts[type] || 0) + qty

      if (type !== 'Site' && type !== 'Avatar') {
        totalMana += getManaCost(card) * qty
        manaCards += qty
      }

      if (type === 'Minion' && card.attack != null && card.defence != null) {
        totalAtk += card.attack * qty
        totalDef += card.defence * qty
        minionCount += qty
      }

      getCardElements(card).forEach((el) => {
        elementCounts[el] = (elementCounts[el] || 0) + qty
      })

      // Rarity - spells only, so courts and other atlas sites don't
      // inflate the elite and unique counts
      if (type !== 'Site' && type !== 'Avatar') {
        const rarity = card.rarity || 'Unknown'
        rarityCounts[rarity] = (rarityCounts[rarity] || 0) + qty
        rarityTotal += qty
      }

      // Keywords from rules text
      const rt = (card.rules_text || '').toLowerCase()
      KEYWORDS.forEach((kw) => {
        if (rt.includes(kw.toLowerCase())) {
          keywordCounts[kw] = (keywordCounts[kw] || 0) + qty
        }
      })

      // Subtypes
      if (card.sub_types) {
        card.sub_types.split(',').forEach((st) => {
          const trimmed = st.trim()
          if (trimmed) subtypeCounts[trimmed] = (subtypeCounts[trimmed] || 0) + qty
        })
      }
    })

    const elTotal = Object.values(elementCounts).reduce((s, v) => s + v, 0)
    const typeSegs = CARD_TYPE_ORDER.filter((t) => typeCounts[t]).map((t) => ({
      label: t === 'Site' ? 'Atlas' : t, count: typeCounts[t],
      pct: (typeCounts[t] / total) * 100, color: TYPE_COLORS[t] || '#6b7280',
    }))
    const elSegs = ELEMENTS.filter((e) => elementCounts[e]).map((e) => ({
      label: e, count: elementCounts[e],
      pct: elTotal ? (elementCounts[e] / elTotal) * 100 : 0, color: ELEMENT_COLORS[e],
    }))
    const raritySegs = [...RARITIES, 'Unknown'].filter((r) => rarityCounts[r]).map((r) => ({
      label: r, count: rarityCounts[r],
      pct: rarityTotal ? (rarityCounts[r] / rarityTotal) * 100 : 0, color: RARITY_COLORS[r] || '#6b7280',
    }))

    // Sort keywords and subtypes by count desc
    const keywordEntries = Object.entries(keywordCounts)
      .sort(([, a], [, b]) => b - a)
      .map(([label, count]) => ({ label, count }))
    const maxKeyword = keywordEntries[0]?.count || 0

    const subtypeEntries = Object.entries(subtypeCounts)
      .sort(([, a], [, b]) => b - a)
      .map(([label, count]) => ({ label, count }))
    const maxSubtype = subtypeEntries[0]?.count || 0

    return {
      total, avgMana: manaCards ? (totalMana / manaCards).toFixed(2) : '-',
      minions: typeCounts.Minion || 0,
      spells: (typeCounts.Magic || 0) + (typeCounts.Artifact || 0) + (typeCounts.Aura || 0),
      sites: typeCounts.Site || 0,
      avgAtk: minionCount ? (totalAtk / minionCount).toFixed(1) : null,
      avgDef: minionCount ? (totalDef / minionCount).toFixed(1) : null,
      typeSegs, elSegs, raritySegs,
      keywordEntries, maxKeyword,
      subtypeEntries, maxSubtype,
    }
  }, [cards])

  const [showDetailsState, setShowDetails] = useState(true)
  const showDetails = bare || showDetailsState

  return (
    <div className={`${bare ? '' : 'bg-bg-surface border border-border rounded-lg p-4'} space-y-4`} data-testid="deck-full-stats">
      {/* Top row: key numbers */}
      {!bare && <div className="flex flex-wrap gap-x-6 gap-y-1 text-sm">
        <div><span className="text-text-muted">Cards: </span><span className="font-medium">{stats.total}</span></div>
        <div><span className="text-text-muted">Avg Mana: </span><span className="font-medium">{stats.avgMana}</span></div>
        <div><span className="text-text-muted">Spell:Minion: </span><span className="font-medium">{stats.spells}:{stats.minions}</span></div>
        {stats.sites > 0 && <div><span className="text-text-muted">Sites: </span><span className="font-medium">{stats.sites}</span></div>}
        {stats.avgAtk && (
          <div><span className="text-text-muted">Avg Minion: </span><span className="font-medium">{stats.avgAtk}/{stats.avgDef}</span></div>
        )}
        <button
          onClick={() => setShowDetails((v) => !v)}
          className="text-xs text-secondary hover:underline ml-auto"
        >
          {showDetails ? 'Hide Details' : 'Show Details'}
        </button>
      </div>}

      {showDetails && (
        <>
          {/* Row 1: Distribution bar charts */}
          <div className={`grid grid-cols-1 ${wide('md:grid-cols-3')} gap-4`}>
            {stats.typeSegs.length > 0 && (
              <div>
                <div className="text-text-muted font-semibold uppercase tracking-wider text-[10px] mb-2">Types</div>
                <div className="space-y-1.5">
                  {stats.typeSegs.map((s) => (
                    <div key={s.label} className="flex items-center gap-2 text-xs">
                      <span className="w-14 text-text-muted text-right shrink-0">{s.label}</span>
                      <div className="flex-1 h-4 bg-bg-elevated rounded overflow-hidden">
                        <div className="h-full rounded" style={{ width: `${s.pct}%`, backgroundColor: s.color, opacity: 0.7 }} />
                      </div>
                      <span className="w-6 font-medium text-right shrink-0">{s.count}</span>
                    </div>
                  ))}
                </div>
              </div>
            )}
            {stats.elSegs.length > 0 && (
              <div>
                <div className="text-text-muted font-semibold uppercase tracking-wider text-[10px] mb-2">Elements</div>
                <div className="space-y-1.5">
                  {stats.elSegs.map((s) => (
                    <div key={s.label} className="flex items-center gap-2 text-xs">
                      <span className="w-14 text-text-muted text-right shrink-0">{s.label}</span>
                      <div className="flex-1 h-4 bg-bg-elevated rounded overflow-hidden">
                        <div className="h-full rounded" style={{ width: `${s.pct}%`, backgroundColor: s.color, opacity: 0.7 }} />
                      </div>
                      <span className="w-12 font-medium text-right shrink-0">{s.count} <span className="text-text-muted">({Math.round(s.pct)}%)</span></span>
                    </div>
                  ))}
                </div>
              </div>
            )}
            {stats.raritySegs.length > 0 && (
              <div>
                <div className="text-text-muted font-semibold uppercase tracking-wider text-[10px] mb-2">Spell Rarity</div>
                <div className="space-y-1.5">
                  {stats.raritySegs.map((s) => (
                    <div key={s.label} className="flex items-center gap-2 text-xs">
                      <span className="w-14 text-text-muted text-right shrink-0">{s.label}</span>
                      <div className="flex-1 h-4 bg-bg-elevated rounded overflow-hidden">
                        <div className="h-full rounded" style={{ width: `${s.pct}%`, backgroundColor: s.color, opacity: 0.7 }} />
                      </div>
                      <span className="w-6 font-medium text-right shrink-0">{s.count}</span>
                    </div>
                  ))}
                </div>
              </div>
            )}
          </div>

          {/* Row 2: Mana Curves + Minion Stats */}
          <div className="flex flex-wrap gap-6 items-start">
            <div className={narrow ? 'w-full' : 'min-w-[180px] max-w-xs flex-1'}>
              <div className="text-xs text-text-muted font-semibold uppercase tracking-wider mb-1">Mana Curve</div>
              <ManaCurve cards={cards} />
            </div>
            <div className={narrow ? 'w-full' : 'min-w-[180px] max-w-xs flex-1'}>
              <div className="text-xs text-text-muted font-semibold uppercase tracking-wider mb-1">Curve by Type</div>
              <StackedManaCurve cards={cards} />
              <div className="flex flex-wrap gap-2 mt-1">
                {['Minion', 'Magic', 'Artifact', 'Aura'].map((t) => (
                  <span key={t} className="flex items-center gap-1 text-[10px] text-text-muted">
                    <span className="w-2 h-2 rounded-sm" style={{ backgroundColor: TYPE_COLORS[t] }} />{t}
                  </span>
                ))}
              </div>
            </div>
            <div className={narrow ? 'w-full' : 'min-w-[220px] max-w-xs flex-1'}>
              <div className="text-xs text-text-muted font-semibold uppercase tracking-wider mb-1">Power Curve</div>
              <PowerCurve cards={cards} />
            </div>
          </div>

          {/* Row 3: Threshold Demand + Threshold Odds */}
          <div className="flex flex-wrap gap-x-8 gap-y-4 items-start">
            <div className="shrink-0">
              <div className="text-xs text-text-muted font-semibold uppercase tracking-wider mb-2">Threshold Demand</div>
              <ThresholdDemand cards={cards} />
            </div>
            <div className={`min-w-0 w-full ${wide('md:w-auto md:flex-1')}`}>
              <ThresholdOdds cards={cards} avatarName={avatarName} />
            </div>
          </div>

          {/* Row 4: Keywords + Subtypes */}
          <div className={`grid grid-cols-1 ${wide('md:grid-cols-2')} gap-4`}>
            {stats.keywordEntries.length > 0 && (
              <div>
                <div className="text-xs text-text-muted font-semibold uppercase tracking-wider mb-2">Keywords</div>
                <HorizontalBarChart entries={stats.keywordEntries} maxCount={stats.maxKeyword} color="text-secondary" />
              </div>
            )}
            {stats.subtypeEntries.length > 0 && (
              <div>
                <div className="text-xs text-text-muted font-semibold uppercase tracking-wider mb-2">Subtypes</div>
                <HorizontalBarChart entries={stats.subtypeEntries} maxCount={stats.maxSubtype} color="text-primary" />
              </div>
            )}
          </div>
        </>
      )}
    </div>
  )
}
