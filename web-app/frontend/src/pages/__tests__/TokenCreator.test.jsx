import { describe, it, expect, vi, beforeEach } from 'vitest'
import { render, screen, fireEvent } from '@testing-library/react'
import { MemoryRouter } from 'react-router-dom'

const pilots = { token_creator: false }
vi.mock('@/api/pilots', () => ({ getPilots: vi.fn(() => Promise.resolve({ pilots })) }))

import TokenCreator from '../TokenCreator'
import { resetPilotCache } from '@/hooks/usePilot'
import { cardDims, minZoom, safeFileName } from '@/components/tokens/drawToken'
import { FORMATS, FRAME_COLORS, ELEMENTS, DEFAULT_TOKEN } from '@/components/tokens/tokenTemplates'
import { exportSettings, importSettings, settingsFileName } from '@/components/tokens/tokenSettings'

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
    // Full art + the Banner frame Bruce picked (2026-12-10)
    expect(FORMATS.map((f) => f.id)).toEqual(['full-art', 'banner'])
    fireEvent.click(screen.getByRole('button', { name: 'Banner' }))
    expect(screen.getByRole('button', { name: 'Banner' }).getAttribute('aria-pressed')).toBe('true')
    // Summit's own threshold symbols + bursts (Bruce 2026-12-10)
    expect(screen.getByRole('heading', { name: 'Threshold' })).toBeTruthy()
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

describe('Layout moves and settings file (Bruce 2026-12-10)', () => {
  beforeEach(() => resetPilotCache())

  it('moves and resizes a picked part with the sliders and nudges', async () => {
    pilots.token_creator = true
    page()
    await screen.findByTestId('token-canvas')
    expect(screen.queryByTestId('layout-controls')).toBeNull()
    const nameBtn = screen.getAllByRole('button', { name: 'Name' })[0]
    fireEvent.click(nameBtn)
    expect(screen.getByTestId('layout-controls')).toBeTruthy()
    fireEvent.change(screen.getByLabelText('Name size'), { target: { value: '150' } })
    expect(screen.getByText('Size 150%')).toBeTruthy()
    fireEvent.click(screen.getByTitle('Nudge up'))
    expect(screen.getByText('Up / down -4')).toBeTruthy()
    fireEvent.click(screen.getByRole('button', { name: 'Reset name' }))
    expect(screen.getByText('Size 100%')).toBeTruthy()
    // The fade only moves up and down
    fireEvent.click(screen.getByRole('button', { name: 'Bottom fade / box' }))
    expect(screen.queryByLabelText('Bottom fade / box size')).toBeNull()
    expect(screen.queryByLabelText('Bottom fade / box left / right')).toBeNull()
    expect(screen.getByLabelText('Bottom fade / box up / down')).toBeTruthy()
  })

  it('round-trips settings and rejects other files', () => {
    const tok = {
      ...DEFAULT_TOKEN,
      name: 'Frog',
      frameColor: 'ember',
      threshold: { air: 0, earth: 0, fire: 2, water: 1 },
      adjust: { name: { x: 10, y: -30, size: 140 }, fade: { x: 99, y: 20, size: 300 } },
    }
    const back = importSettings(exportSettings(tok))
    expect(back.name).toBe('Frog')
    expect(back.frameColor).toBe('ember')
    expect(back.threshold).toEqual({ air: 0, earth: 0, fire: 2, water: 1 })
    expect(back.adjust.name).toEqual({ x: 10, y: -30, size: 140 })
    expect(back.adjust.fade).toEqual({ x: 0, y: 20, size: 100 })
    expect(() => importSettings('nope')).toThrow(/not a token settings file/)
    expect(() => importSettings('{"token":{}}')).toThrow(/not a token settings file/)
    // Bad values fall back to safe ones
    const odd = importSettings(JSON.stringify({ kind: 'summit-token-settings', token: { frameColor: 'x', adjust: { name: { size: 9999 } }, threshold: { fire: 9, water: 9 } } }))
    expect(odd.frameColor).toBe(DEFAULT_TOKEN.frameColor)
    expect(odd.adjust.name.size).toBe(250)
    expect(odd.threshold.fire + odd.threshold.water).toBeLessThanOrEqual(5)
    expect(settingsFileName('My Frog!')).toBe('My-Frog-token-settings.json')
  })
})
