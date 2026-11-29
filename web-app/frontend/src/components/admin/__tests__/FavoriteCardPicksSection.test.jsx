import { describe, it, expect, vi } from 'vitest'
import { screen, waitFor } from '@testing-library/react'
import { renderWithRouter } from '@/test/test-utils'
import FavoriteCardPicksSection from '../FavoriteCardPicksSection'
import { get } from '@/api/client'

vi.mock('@/api/client', () => ({ get: vi.fn() }))

describe('FavoriteCardPicksSection', () => {
  it('lists each card with how many picked it', async () => {
    get.mockResolvedValue({
      favorite: [{ name: 'Sinkhole', count: 3, image: 's.png' }, { name: 'Abundance', count: 1, image: null }],
      least_favorite: [],
      favorite_players: 4,
      least_favorite_players: 0,
    })
    renderWithRouter(<FavoriteCardPicksSection />)
    await waitFor(() => expect(screen.getByText('Sinkhole')).toBeInTheDocument())
    expect(screen.getByText('Sinkhole').closest('a').getAttribute('href')).toBe('/card/Sinkhole')
    expect(screen.getByText('3')).toBeInTheDocument()
    expect(screen.getByText('4 players')).toBeInTheDocument()
    expect(screen.getByText('Nobody has picked one yet.')).toBeInTheDocument()
  })
})
