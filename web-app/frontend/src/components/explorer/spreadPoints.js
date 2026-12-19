// Pins that sit on exactly the same spot (two stores in one town that we
// could only place on the town) hide each other, so only one can be clicked.
// Fan them out in a small ring, about 150 m across, so each gets its own pin.
const RING_DEGREES = 0.0015

export function spreadOverlappingPoints(points = []) {
  const groups = new Map()
  for (const point of points) {
    const key = `${point.latitude},${point.longitude}`
    if (!groups.has(key)) groups.set(key, [])
    groups.get(key).push(point)
  }
  const moved = new Map()
  for (const group of groups.values()) {
    if (group.length < 2) continue
    group.forEach((point, index) => {
      const angle = (2 * Math.PI * index) / group.length
      // Longitude degrees shrink towards the poles; keep the ring round.
      const squash = Math.max(Math.cos((point.latitude * Math.PI) / 180), 0.2)
      moved.set(point, {
        ...point,
        latitude: point.latitude + RING_DEGREES * Math.sin(angle),
        longitude: point.longitude + (RING_DEGREES * Math.cos(angle)) / squash,
      })
    })
  }
  return points.map((point) => moved.get(point) || point)
}
