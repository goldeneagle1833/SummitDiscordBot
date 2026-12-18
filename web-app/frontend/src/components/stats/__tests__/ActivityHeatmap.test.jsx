import { describe, it, expect } from 'vitest'
import { localActivityGrid, localNow } from '../ActivityHeatmap'

describe('localActivityGrid', () => {
  it('puts each UTC hour on the device-local day and hour', () => {
    const hour = Date.UTC(2026, 11, 14, 1) / 3600000 // Mon Dec 14 2026, 01:00 UTC
    const grid = localActivityGrid([[hour, 3], [hour + 1, 2]])
    const d = new Date(hour * 3600000)
    expect(grid[d.getDay()][d.getHours()]).toBe(3)
    const next = new Date((hour + 1) * 3600000)
    expect(grid[next.getDay()][next.getHours()]).toBe(2)
    expect(grid.flat().reduce((a, b) => a + b, 0)).toBe(5)
  })

  it('handles no data', () => {
    expect(localActivityGrid(undefined).flat().every(v => v === 0)).toBe(true)
  })

  it('reports the device day and hour for now', () => {
    const now = new Date(2026, 11, 16, 15, 30)
    expect(localNow(now)).toEqual({ dow: 3, hour: 15 })
  })
})
