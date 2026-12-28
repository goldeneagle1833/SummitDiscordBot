import { describe, it, expect } from 'vitest'
import { spreadOverlappingPoints } from '../spreadPoints'

describe('spreadOverlappingPoints', () => {
  it('gives pins on the same spot their own places', () => {
    const points = [
      { id: 1, latitude: 45.52, longitude: -122.67 },
      { id: 2, latitude: 45.52, longitude: -122.67 },
      { id: 3, latitude: 40, longitude: -80 },
    ]
    const out = spreadOverlappingPoints(points)
    expect(out.map((p) => p.id)).toEqual([1, 2, 3])
    expect(`${out[0].latitude},${out[0].longitude}`).not.toEqual(`${out[1].latitude},${out[1].longitude}`)
    for (const p of out.slice(0, 2)) {
      expect(Math.abs(p.latitude - 45.52)).toBeLessThan(0.002)
      expect(Math.abs(p.longitude + 122.67)).toBeLessThan(0.003)
    }
    expect(out[2]).toBe(points[2])
  })

  it('leaves lone pins alone', () => {
    const points = [{ id: 1, latitude: 1, longitude: 2 }]
    expect(spreadOverlappingPoints(points)[0]).toBe(points[0])
  })
})
