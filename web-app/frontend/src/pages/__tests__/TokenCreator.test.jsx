import { describe, it, expect, vi, beforeEach } from 'vitest'
import { render, screen, fireEvent } from '@testing-library/react'
import { MemoryRouter } from 'react-router-dom'

const pilots = { token_creator: false }
vi.mock('@/api/pilots', () => ({ getPilots: vi.fn(() => Promise.resolve({ pilots })) }))

import TokenCreator from '../TokenCreator'
import { resetPilotCache } from '@/hooks/usePilot'
import { safeFileName } from '@/components/tokens/drawToken'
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
    expect(screen.queryByText(/Threshold/)).toBeNull()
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

})

describe('safeFileName', () => {
  it('keeps letters and numbers only', () => {
    expect(safeFileName('Horns of Behemoth!')).toBe('Horns-of-Behemoth-summit-token.png')
    expect(safeFileName('')).toBe('token-summit-token.png')
  })
})
