import { describe, it, expect } from 'vitest'
import { render, screen, fireEvent } from '@testing-library/react'
import { MemoryRouter } from 'react-router-dom'
import MetaMap, { nearestDot } from '@/components/meta/MetaMap'

const rows = [
  { avatar: 'Sorcerer', share: 12, winRate: 52, games: 300, tier: 'S' },
  { avatar: 'Seer', share: 2, winRate: 48, games: 40, tier: 'B' },
  { avatar: 'Pathfinder', share: 6, winRate: 40, games: 44, tier: 'B' },
]

const pickedText = (name) => screen.queryByText((_, el) => el?.tagName === 'P' && el.textContent.startsWith(`${name} `))

function renderMap() {
  const out = render(<MemoryRouter><MetaMap archetypes={rows} /></MemoryRouter>)
  const svg = out.container.querySelector('svg[viewBox]')
  const [, , w, h] = svg.getAttribute('viewBox').split(' ').map(Number)
  // Draw the chart 1:1 so a click's screen spot equals its chart spot.
  svg.getBoundingClientRect = () => ({ left: 0, top: 0, width: w, height: h, right: w, bottom: h })
  const dotAt = (name) => {
    const g = out.container.querySelector(`[data-dot-hit="${name}"]`).parentElement
    const [, x, y] = g.style.transform.match(/translate\(([-\d.]+)px, ([-\d.]+)px\)/).map(Number)
    return { x, y }
  }
  return { ...out, svg, dotAt }
}

describe('meta map tap areas', () => {
  it('finds the nearest dot within the radius only', () => {
    const pts = [{ avatar: 'A', x: 10, y: 10 }, { avatar: 'B', x: 40, y: 10 }]
    expect(nearestDot(pts, 22, 10, 28).avatar).toBe('A')
    expect(nearestDot(pts, 30, 10, 28).avatar).toBe('B')
    expect(nearestDot(pts, 200, 200, 28)).toBeNull()
  })

  it('picks a dot from its bigger see-through tap area', () => {
    const { container } = renderMap()
    expect(pickedText('Seer')).toBeNull()
    fireEvent.click(container.querySelector('[data-dot-hit="Seer"]'))
    expect(pickedText('Seer')).not.toBeNull()
  })

  it('picks the nearest dot from a click on empty map close by', () => {
    const { svg, dotAt } = renderMap()
    const p = dotAt('Pathfinder')
    fireEvent.click(svg, { clientX: p.x + 18, clientY: p.y + 6 })
    expect(pickedText('Pathfinder')).not.toBeNull()
    // A click far from every dot changes nothing.
    fireEvent.click(svg, { clientX: 2, clientY: 2 })
    expect(pickedText('Pathfinder')).not.toBeNull()
  })

  it('picks a dot by clicking its name', () => {
    const { container } = renderMap()
    const label = container.querySelector('[data-dot-label="Sorcerer"]')
    fireEvent.click(label)
    expect(pickedText('Sorcerer')).not.toBeNull()
  })
})
