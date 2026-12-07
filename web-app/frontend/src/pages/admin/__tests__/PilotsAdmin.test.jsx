import { describe, it, expect, vi } from 'vitest'
import { render, screen, waitFor, fireEvent } from '@testing-library/react'
import { MemoryRouter } from 'react-router-dom'

const list = [
  { name: 'limited_leaderboard', enabled: false, saved: false, label: 'Limited leaderboard', description: 'x', where: 'website' },
  { name: 'RankedQueue', enabled: true, saved: true, label: 'Ranked queue', description: 'y', where: 'bot' },
]
vi.mock('@/api/pilots', () => ({
  getAdminPilots: vi.fn(() => Promise.resolve({ pilots: list })),
  setPilot: vi.fn((name, enabled) => Promise.resolve({
    pilots: list.map((p) => (p.name === name ? { ...p, enabled } : p)),
  })),
  getPilots: vi.fn(() => Promise.resolve({ pilots: {} })),
}))

import PilotsAdmin from '../PilotsAdmin'
import { setPilot } from '@/api/pilots'

describe('PilotsAdmin', () => {
  it('lists pilots by where they are used and turns one on', async () => {
    render(<MemoryRouter><PilotsAdmin /></MemoryRouter>)
    await waitFor(() => expect(screen.getByText('Limited leaderboard')).toBeTruthy())
    expect(screen.getByText('Website')).toBeTruthy()
    expect(screen.getByText('Discord bot')).toBeTruthy()
    const sw = screen.getByRole('switch', { name: 'Limited leaderboard on or off' })
    expect(sw.getAttribute('aria-checked')).toBe('false')
    fireEvent.click(sw)
    await waitFor(() => expect(setPilot).toHaveBeenCalledWith('limited_leaderboard', true))
    await waitFor(() => expect(screen.getByRole('switch', { name: 'Limited leaderboard on or off' }).getAttribute('aria-checked')).toBe('true'))
  })

  it('asks before turning off a bot queue', async () => {
    const confirm = vi.spyOn(window, 'confirm').mockReturnValue(false)
    setPilot.mockClear()
    render(<MemoryRouter><PilotsAdmin /></MemoryRouter>)
    await waitFor(() => expect(screen.getByText('Ranked queue')).toBeTruthy())
    fireEvent.click(screen.getByRole('switch', { name: 'Ranked queue on or off' }))
    expect(confirm).toHaveBeenCalled()
    expect(setPilot).not.toHaveBeenCalled()
    confirm.mockRestore()
  })
})
