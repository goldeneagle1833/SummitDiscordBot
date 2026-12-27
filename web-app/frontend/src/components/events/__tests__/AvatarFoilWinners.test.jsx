import { describe, it, expect, vi, beforeEach } from 'vitest'
import { screen } from '@testing-library/react'
import { renderWithRouter } from '@/test/test-utils'
import { AvatarFoilWinners } from '../RainbowFoilWinners'

vi.mock('@/api/client', () => ({ get: vi.fn(), post: vi.fn(), put: vi.fn(), del: vi.fn() }))
import { get } from '@/api/client'

const DATA = {
  success: true,
  total_foils: 3,
  events: [
    { key: 'gencon', name: 'GenCon Crossroads 2025', folder: 'Gencon2025', winners: [{ avatar: 'Druid', player: 'Duo', user_id: null }], extra_players: [] },
    { key: 'aotr', name: 'Avatar of the Realm 2026 (Boston)', folder: null, winners: [
      { avatar: 'Druid', player: 'Cameron', user_id: '7' },
      { avatar: 'Witch', player: 'Trouthammer', user_id: null },
    ], extra_players: [] },
  ],
}

describe('AvatarFoilWinners', () => {
  beforeEach(() => {
    get.mockImplementation((url) => (url === '/api/rainbow-foils' ? Promise.resolve(DATA) : Promise.resolve([])))
  })

  it("lists only this Avatar's foils, newest event first, matching any letter case", async () => {
    renderWithRouter(<AvatarFoilWinners avatarName="druid" />)
    const cameron = await screen.findByRole('link', { name: 'Cameron' })
    expect(cameron).toHaveAttribute('href', '/player/7')
    expect(screen.getByText('Duo')).toBeInTheDocument()
    expect(screen.queryByText('Trouthammer')).not.toBeInTheDocument()
    expect(screen.getByRole('link', { name: 'GenCon Crossroads 2025' })).toHaveAttribute('href', '/top-8/Gencon2025')
    const names = screen.getAllByText(/Cameron|Duo/).map((n) => n.textContent)
    expect(names).toEqual(['Cameron', 'Duo'])
  })

  it('says so when nobody has won one', async () => {
    renderWithRouter(<AvatarFoilWinners avatarName="Templar" />)
    expect(await screen.findByText(/No rainbow foils won with Templar yet/)).toBeInTheDocument()
  })
})
