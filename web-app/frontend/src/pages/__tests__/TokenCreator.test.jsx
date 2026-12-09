import { describe, it, expect, vi, beforeEach } from 'vitest'
import { render, screen, fireEvent, waitFor } from '@testing-library/react'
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

  it('shows the editor with formats, colours and export when the pilot is on', async () => {
    pilots.token_creator = true
    page()
    expect(await screen.findByTestId('token-canvas')).toBeTruthy()
    for (const f of FORMATS) expect(screen.getByRole('button', { name: f.label })).toBeTruthy()
    for (const c of FRAME_COLORS) expect(screen.getByRole('button', { name: c.label })).toBeTruthy()
    expect(screen.getAllByRole('button', { name: 'Fire' }).length).toBe(1)
    expect(ELEMENTS.length).toBe(5)
    expect(screen.getByRole('button', { name: 'Download PNG' })).toBeTruthy()
    expect(screen.getByText(/placeholders/)).toBeTruthy()

    fireEvent.click(screen.getByRole('button', { name: 'Arched window' }))
    expect(screen.getByRole('button', { name: 'Arched window' }).getAttribute('aria-pressed')).toBe('true')
  })

  it('caps threshold at 3 per element and 5 in all', async () => {
    pilots.token_creator = true
    page()
    await screen.findByTestId('token-canvas')
    const more = (k) => fireEvent.click(screen.getByRole('button', { name: `More ${k}` }))
    for (let i = 0; i < 5; i += 1) more('fire')
    await waitFor(() => expect(screen.getByText('3 of 5 symbols')).toBeTruthy())
    more('water'); more('water'); more('water')
    expect(screen.getByText('5 of 5 symbols')).toBeTruthy()
  })
})

describe('safeFileName', () => {
  it('keeps letters and numbers only', () => {
    expect(safeFileName('Horns of Behemoth!')).toBe('Horns-of-Behemoth-summit-token.png')
    expect(safeFileName('')).toBe('token-summit-token.png')
  })
})
