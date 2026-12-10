import { describe, it, expect, vi, beforeEach } from 'vitest'
import { render, screen, fireEvent } from '@testing-library/react'
import { MemoryRouter } from 'react-router-dom'

const pilots = { token_creator: false }
vi.mock('@/api/pilots', () => ({ getPilots: vi.fn(() => Promise.resolve({ pilots })) }))

import TokenCreator from '../TokenCreator'
import { resetPilotCache } from '@/hooks/usePilot'
import { cardDims, minZoom, safeFileName } from '@/components/tokens/drawToken'
import { FORMATS, FRAME_COLORS, ELEMENTS } from '@/components/tokens/tokenTemplates'

const page = () => render(<MemoryRouter><TokenCreator /></MemoryRouter>)

describe('TokenCreator', () => {
  beforeEach(() => resetPilotCache())

  it('is hidden while the token_creator pilot is off', async () => {
    pilots.token_creator = false
    page()
    expect(await screen.findByText(/being tested by a few players/)).toBeTruthy()
    expect(screen.queryByTestId('token-canvas')).toBeNull()
  })

  it('shows the full art editor with colours and export when the pilot is on', async () => {
    pilots.token_creator = true
    page()
    expect(await screen.findByTestId('token-canvas')).toBeTruthy()
    // Full art only, no threshold symbols (Bruce 2026-12-09)
    expect(FORMATS.map((f) => f.id)).toEqual(['full-art'])
    // Summit's own threshold symbols + bursts (Bruce 2026-12-10)
    expect(screen.getByText('Threshold')).toBeTruthy()
    expect(screen.getByRole('button', { name: 'More Fire' })).toBeTruthy()
    expect(screen.getByRole('button', { name: /Star burst/ })).toBeTruthy()
    // Two uploads: main image + the player's own logo (no Summit logo)
    expect(screen.getByRole('button', { name: 'Upload main image' })).toBeTruthy()
    expect(screen.getByRole('button', { name: 'Upload logo' })).toBeTruthy()
    expect(screen.getByTestId('token-logo-file').getAttribute('accept')).toBe('image/*')
    for (const c of FRAME_COLORS) expect(screen.getByRole('button', { name: c.label })).toBeTruthy()
    expect(screen.getAllByRole('button', { name: 'Fire' }).length).toBe(1)
    expect(ELEMENTS.length).toBe(5)
    expect(screen.getByRole('button', { name: 'Download PNG' })).toBeTruthy()
    expect(screen.getByText(/placeholders/)).toBeTruthy()

    fireEvent.click(screen.getByRole('button', { name: 'Parchment' }))
    expect(screen.getByRole('button', { name: 'Parchment' }).getAttribute('aria-pressed')).toBe('true')
  })

  it('caps threshold at 3 per element and 5 in all', async () => {
    pilots.token_creator = true
    page()
    await screen.findByTestId('token-canvas')
    const more = (k) => fireEvent.click(screen.getByRole('button', { name: `More ${k}` }))
    const count = (k) => screen.getByRole('button', { name: `More ${k}` }).previousSibling.textContent
    for (let i = 0; i < 5; i += 1) more('Fire')
    expect(count('Fire')).toBe('3')
    more('Water'); more('Water'); more('Water')
    expect(count('Water')).toBe('2')
  })

  it('switches to a landscape card for site tokens', async () => {
    pilots.token_creator = true
    page()
    const canvas = await screen.findByTestId('token-canvas')
    expect(canvas.style.aspectRatio).toBe('816 / 1110')
    fireEvent.click(screen.getByRole('button', { name: 'Landscape' }))
    expect(screen.getByRole('button', { name: 'Landscape' }).getAttribute('aria-pressed')).toBe('true')
    expect(canvas.style.aspectRatio).toBe('1110 / 816')
    expect(screen.getByText(/1110 × 816 px/)).toBeTruthy()
  })
})

describe('cardDims / minZoom', () => {
  it('swaps width and height for landscape cards', () => {
    expect(cardDims({ orientation: 'portrait' })).toMatchObject({ W: 816, H: 1110 })
    const land = cardDims({ orientation: 'landscape' })
    expect(land).toMatchObject({ W: 1110, H: 816 })
    expect(land.safe.right).toBe(1110 - 66)
  })

  it('lets a wide picture zoom out until the whole picture fits', () => {
    const wide = { naturalWidth: 2000, naturalHeight: 1000 }
    // Portrait card: cover = 1110/1000, contain = 816/2000
    expect(minZoom(wide, { orientation: 'portrait' })).toBeCloseTo((816 / 2000) / (1110 / 1000))
    expect(minZoom(null, {})).toBe(1)
  })
})

describe('safeFileName', () => {
  it('keeps letters and numbers only', () => {
    expect(safeFileName('Horns of Behemoth!')).toBe('Horns-of-Behemoth-summit-token.png')
    expect(safeFileName('')).toBe('token-summit-token.png')
  })
})
