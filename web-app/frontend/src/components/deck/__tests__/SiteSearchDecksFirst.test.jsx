import { describe, it, expect, vi } from 'vitest'
import { render, screen, fireEvent } from '@testing-library/react'
import { MemoryRouter } from 'react-router-dom'

vi.mock('@/api/search', () => ({
  searchSite: vi.fn(() => Promise.resolve({ groups: {
    players: [{ user_id: '1', display_name: 'Necro Ned', page: '/player/1' }],
    avatars: [{ name: 'Necromancer', page: '/avatar/Necromancer' }],
    decks: [{ deck_id: 'd1', deck_name: 'Bone Pile', avatar: 'Necromancer', elements: [] }],
  } })),
}))

import SiteSearch from '@/components/search/SiteSearch'

async function search(props) {
  render(<MemoryRouter><SiteSearch {...props} /></MemoryRouter>)
  fireEvent.change(screen.getByRole('combobox'), { target: { value: 'necro' } })
  await screen.findByText('Bone Pile')
  return screen.getAllByRole('group').map((g) => g.getAttribute('aria-label'))
}

describe('SiteSearch decksFirst (top bar)', () => {
  it('lists decks, then Avatars, then the rest, with a link to all of that Avatar', async () => {
    expect(await search({ decksFirst: true })).toEqual(['Decks', 'Avatars', 'Players'])
    expect(screen.getByRole('option', { name: 'All Necromancer decks' })).toBeInTheDocument()
  })

  it('keeps players first in the home box', async () => {
    expect(await search({})).toEqual(['Players', 'Avatars', 'Decks'])
    expect(screen.queryByRole('option', { name: 'All Necromancer decks' })).not.toBeInTheDocument()
  })
})
