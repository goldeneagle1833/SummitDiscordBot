/**
 * Peak Activity Hours heatmap: 7 rows (Sun-Sat) x 24 hours, Eastern time.
 * Shared by the admin dashboard and the public Fun Stats page.
 */

export const DAYS = ['Sun', 'Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat']
const HOURS = Array.from({ length: 24 }, (_, h) =>
  h === 0 ? '12a' : h < 12 ? `${h}a` : h === 12 ? '12p' : `${h - 12}p`
)

function heatColor(intensity) {
  if (intensity <= 0.5) {
    const t = intensity * 2
    return `rgb(220, ${Math.round(60 + t * 160)}, ${Math.round(50 + t * 10)})`
  }
  const t = (intensity - 0.5) * 2
  return `rgb(${Math.round(220 - t * 170)}, ${Math.round(220 - t * 30)}, ${Math.round(60 + t * 30)})`
}

/** Eastern date ("YYYY-MM-DD"), day of week (0 = Sun) and hour for a moment. */
export function easternNow(now = new Date()) {
  const parts = Object.fromEntries(
    new Intl.DateTimeFormat('en-US', {
      timeZone: 'America/New_York', year: 'numeric', month: '2-digit', day: '2-digit',
      weekday: 'short', hour: 'numeric', hourCycle: 'h23',
    }).formatToParts(now).map(p => [p.type, p.value])
  )
  return {
    date: `${parts.year}-${parts.month}-${parts.day}`,
    dow: DAYS.indexOf(parts.weekday),
    hour: Number(parts.hour) % 24,
  }
}

/** This device's day of week (0 = Sun) and hour, right now. */
export function localNow(now = new Date()) {
  return { dow: now.getDay(), hour: now.getHours() }
}

/** Short name of this device's time zone, like "CST" or "GMT+1". */
export function localZoneName(now = new Date()) {
  try {
    const part = new Intl.DateTimeFormat('en-US', { timeZoneName: 'short' })
      .formatToParts(now).find(p => p.type === 'timeZoneName')
    return part?.value || ''
  } catch {
    return ''
  }
}

/**
 * 7x24 grid (Sunday first) in this device's time zone from [UTC epoch hour, count] rows.
 * Each hour is converted on its own date, so daylight saving lands right.
 */
export function localActivityGrid(hours) {
  const grid = Array.from({ length: 7 }, () => Array(24).fill(0))
  for (const [hour, count] of hours || []) {
    const d = new Date(hour * 3600000)
    grid[d.getDay()][d.getHours()] += count
  }
  return grid
}

export default function ActivityHeatmap({ data, now = null }) {
  if (!data?.length) return <p className="text-text-muted text-sm">No data.</p>
  const maxVal = Math.max(...data.flat(), 1)
  return (
    <div className="overflow-x-auto">
      <div
        className="inline-grid"
        style={{ gridTemplateColumns: '36px repeat(24, 1fr)', gap: 2, minWidth: 680 }}
      >
        <div />
        {HOURS.map(h => (
          <div key={h} className="text-center text-text-muted" style={{ fontSize: 8 }}>{h}</div>
        ))}
        {DAYS.map((day, d) => (
          <div key={day} className="contents">
            <div className="text-text-muted flex items-center" style={{ fontSize: 10 }}>{day}</div>
            {Array.from({ length: 24 }, (_, h) => {
              const val = data[d][h]
              const bg = val === 0 ? 'rgba(255,255,255,0.04)' : heatColor(val / maxVal)
              const isNow = now && now.dow === d && now.hour === h
              return (
                <div
                  key={h}
                  title={`${day} ${h}:00 — ${val} games${isNow ? ' (now)' : ''}`}
                  data-now={isNow ? 'true' : undefined}
                  className="rounded flex items-center justify-center"
                  style={{
                    height: 22, background: bg, fontSize: 8, color: val > 0 ? 'rgba(0,0,0,0.65)' : 'transparent',
                    outline: isNow ? '2px solid rgba(255,255,255,0.85)' : undefined, outlineOffset: -1,
                  }}
                >
                  {val || ''}
                </div>
              )
            })}
          </div>
        ))}
      </div>
      <div className="flex items-center gap-1 mt-2 text-xs text-text-muted">
        <span>Less</span>
        {[0, 0.25, 0.5, 0.75, 1].map(v => (
          <div
            key={v}
            className="w-4 h-3 rounded-sm"
            style={{ background: v === 0 ? 'rgba(255,255,255,0.04)' : heatColor(v) }}
          />
        ))}
        <span>More</span>
      </div>
    </div>
  )
}
