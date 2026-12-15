import { describe, it, expect } from 'vitest'
import { render, screen, fireEvent } from '@testing-library/react'
import { MemoryRouter } from 'react-router-dom'
import MetaMap, { zoomView, panView, isZoomed, MAX_ZOOM } from '@/components/meta/MetaMap'

const FULL = { x0: 0, x1: 1, y0: 0, y1: 1 }

describe('meta map zoom maths', () => {
  it('zooms in around the given spot and keeps it in place', () => {
    const v = zoomView(FULL, 2, 0.25, 0.75)
    expect(v.x1 - v.x0).toBeCloseTo(0.5)
    expect(v.y1 - v.y0).toBeCloseTo(0.5)
    // The spot at 25% across stays 25% across the new view.
    expect((0.25 - v.x0) / (v.x1 - v.x0)).toBeCloseTo(0.25)
    expect(isZoomed(v)).toBe(true)
  })

  it('never zooms past the limits or off the map', () => {
    let v = FULL
    for (let i = 0; i < 20; i += 1) v = zoomView(v, 2, 1, 1)
    expect(v.x1 - v.x0).toBeCloseTo(1 / MAX_ZOOM)
    expect(v.x1).toBeLessThanOrEqual(1)
    for (let i = 0; i < 20; i += 1) v = zoomView(v, 0.5)
    expect(v).toEqual(FULL)
    expect(isZoomed(v)).toBe(false)
  })

  it('drags within the map edges', () => {
    const v = zoomView(FULL, 2)
    const moved = panView(v, 0.5, 0)
    expect(moved.x0).toBeCloseTo(0)
    expect(moved.x1 - moved.x0).toBeCloseTo(0.5)
    expect(panView(moved, 10, 0).x0).toBe(0)
  })
})

const rows = [
  { avatar: 'Sorcerer', share: 12, winRate: 52, games: 300, tier: 'S' },
  { avatar: 'Seer', share: 2, winRate: 48, games: 40, tier: 'B' },
  { avatar: 'Pathfinder', share: 2.3, winRate: 49, games: 44, tier: 'B' },
]

describe('meta map zoom buttons', () => {
  it('zooms in, shows Reset, and goes back to the full map', () => {
    render(<MemoryRouter><MetaMap archetypes={rows} /></MemoryRouter>)
    expect(screen.getByLabelText('Zoom out')).toBeDisabled()
    expect(screen.queryByText('Reset')).toBeNull()
    expect(screen.getByText('SLEEPERS')).toBeInTheDocument()
    fireEvent.click(screen.getByLabelText('Zoom in'))
    expect(screen.getByLabelText('Zoom out')).not.toBeDisabled()
    expect(screen.getByText('Reset')).toBeInTheDocument()
    // Corner names only make sense on the full map.
    expect(screen.queryByText('SLEEPERS')).toBeNull()
    fireEvent.click(screen.getByText('Reset'))
    expect(screen.queryByText('Reset')).toBeNull()
    expect(screen.getByText('SLEEPERS')).toBeInTheDocument()
  })
})
