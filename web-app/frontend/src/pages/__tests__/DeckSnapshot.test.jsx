import { describe, it, expect, vi, beforeEach } from 'vitest'
import { screen, waitFor } from '@testing-library/react'
import { renderWithRouter } from '@/test/test-utils'
import DeckSnapshot from '../DeckSnapshot'

vi.mock('@/api/client', () => ({
  get: vi.fn(),
}))

vi.mock('react-router-dom', async () => {
  const actual = await vi.importActual('react-router-dom')
  return { ...actual, useParams: () => ({ matchId: '1000013521', playerId: '296846802924208130' }) }
})

vi.mock('@/api/cards', () => ({ getAvatarImageFiles: vi.fn(() => Promise.resolve(['imposter.png'])) }))

vi.mock('@/components/deck/DeckCardStats', () => ({
  default: ({ cards, avatarName }) => (
    <div data-testid="deck-card-stats">{avatarName}: {cards.map((c) => c.name).join(', ')}</div>
  ),
}))

import { get } from '@/api/client'
import { userEvent } from '@/test/test-utils'

function snapshot(deck) {
  return {
    match_id: 1000013521,
    player_name: 'Alice',
    opponent_name: 'Bob',
    result: 'Win',
    date: '2026-09-01 12:00:00',
    deck,
  }
}

const CARDS = {
  avatar: [{ name: 'Imposter' }],
  spellbook: [{ name: 'Vile Imp', quantity: 3, type: 'Minion' }],
  atlas: [{ name: 'Oasis', quantity: 3, type: 'Site' }],
  sideboard: [],
}

beforeEach(() => {
  vi.clearAllMocks()
})

describe('DeckSnapshot', () => {
  it('offers Try this Deck when the snapshot kept its Curiosa deck id', async () => {
    get.mockResolvedValue(snapshot({ ...CARDS, id: 'cmnncgiyj00pa04jvcvmdwtkc', name: 'Steamed Imposter' }))

    renderWithRouter(<DeckSnapshot />)

    expect(await screen.findByRole('button', { name: /Try this Deck/i })).toBeInTheDocument()
  })

  it('hides the button for decks with no usable deck id', async () => {
    // DraftSorcery snapshots carry no id — there is no URL to hand Sorcery
    // Online, so the button must not appear.
    get.mockResolvedValue(snapshot({ ...CARDS, name: 'Drafted Deck' }))

    renderWithRouter(<DeckSnapshot />)

    await waitFor(() => expect(screen.getByText('Drafted Deck')).toBeInTheDocument())
    expect(screen.queryByRole('button', { name: /Try this Deck/i })).not.toBeInTheDocument()
  })

  it('links a Play Sorcery Online deck back to its deckbuilder and offers Try this Deck from the list', async () => {
    // A PSO-hosted deck keeps its PSO id, which is not a Curiosa id, so the
    // server practice table (which imports from Curiosa) is not used: the box
    // queues with the PSO deck and its practice table is a PSO /play link.
    get.mockResolvedValue(snapshot({
      ...CARDS, id: 'pD-1gXa3cg8c', name: 'Earth/Fire', source: 'sorcery_online',
    }))

    renderWithRouter(<DeckSnapshot />)

    const link = await screen.findByRole('link', { name: /Open in Play Sorcery Online/i })
    expect(link).toHaveAttribute('href', 'https://playsorceryonline.com/?deck=pD-1gXa3cg8c')
    await userEvent.click(screen.getByRole('button', { name: /Try this Deck/i }))
    const practice = await screen.findByRole('link', { name: /practice table/i })
    expect(practice).toHaveAttribute('href', expect.stringContaining('https://playsorceryonline.com/play?'))
  })

  it('has a Card stats view with the deck cards and avatar', async () => {
    get.mockResolvedValue(snapshot({ ...CARDS, name: 'Steamed Imposter' }))

    renderWithRouter(<DeckSnapshot />)

    await userEvent.click(await screen.findByRole('tab', { name: 'Card stats' }))
    expect(screen.getByTestId('deck-card-stats')).toHaveTextContent('Imposter: Vile Imp, Oasis')
  })

  it('uses the new deck page layout: art banner, result line, Visual / List / Card stats tabs', async () => {
    get.mockResolvedValue(snapshot({ ...CARDS, name: 'Steamed Imposter' }))

    renderWithRouter(<DeckSnapshot />)

    const hero = await screen.findByTestId('deck-hero')
    expect(hero).toHaveTextContent('Steamed Imposter')
    expect(hero).toHaveTextContent('Imposter')
    expect(hero).toHaveTextContent('3 / 3')
    expect(screen.getByTestId('snapshot-result')).toHaveTextContent('Win vs Bob')
    expect(screen.getByRole('link', { name: /Back to profile/i })).toHaveAttribute('href', '/player/296846802924208130')
    expect(screen.getAllByRole('tab').map((t) => t.textContent)).toEqual(['Visual', 'List6', 'Card stats'])
    expect(screen.getByRole('tab', { name: 'Visual' })).toHaveAttribute('aria-selected', 'true')
  })

  it('List tab shows the spellbook and atlas sections', async () => {
    get.mockResolvedValue(snapshot({ ...CARDS, name: 'Steamed Imposter' }))

    renderWithRouter(<DeckSnapshot />)

    await userEvent.click(await screen.findByRole('tab', { name: /List/ }))
    expect(screen.getByText('Vile Imp')).toBeInTheDocument()
    expect(screen.getByText('Oasis')).toBeInTheDocument()
    expect(screen.getAllByText(/spellbook/i).length).toBeGreaterThan(0)
    expect(screen.getAllByText(/atlas/i).length).toBeGreaterThan(0)
  })
})
