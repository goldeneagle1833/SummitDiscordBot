import { useState } from 'react'
import { describe, it, expect, vi, beforeEach } from 'vitest'
import { render, screen, fireEvent, waitFor } from '@testing-library/react'
import DeckSearchInput, { looksLikeDeckUrl } from '../DeckSearchInput'

vi.mock('@/api/search', () => ({
  searchSite: vi.fn(async () => ({ groups: { decks: [{ deck_id: 'd1', deck_name: 'Hot Springs', avatar: 'Druid', player: 'Duo', event: 'GenCon', elements: ['Fire', 'Water'] }] } })),
  findDecks: vi.fn(async () => ({ decks: [{ deck_id: 'd2', deck_name: 'Sky Castle', avatar: 'Avatar of Air', player: 'X', event: 'GenCon', elements: ['Air'] }] })),
}))

function Harness({ onLoadUrl, onPickDeck }) {
  const [v, setV] = useState('')
  return <DeckSearchInput value={v} onChange={setV} onLoadUrl={onLoadUrl} onPickDeck={onPickDeck} loading={false} />
}

describe('DeckSearchInput', () => {
  beforeEach(() => vi.clearAllMocks())

  it('tells deck links from search words', () => {
    expect(looksLikeDeckUrl('https://curiosa.io/decks/abc')).toBe(true)
    expect(looksLikeDeckUrl('curiosa.io/decks/abc')).toBe(true)
    expect(looksLikeDeckUrl('fast fire flyers')).toBe(false)
  })

  it('loads a pasted link on Enter', () => {
    const onLoadUrl = vi.fn()
    render(<Harness onLoadUrl={onLoadUrl} onPickDeck={vi.fn()} />)
    const input = screen.getByRole('combobox')
    fireEvent.change(input, { target: { value: 'https://curiosa.io/decks/abc' } })
    fireEvent.keyDown(input, { key: 'Enter' })
    expect(onLoadUrl).toHaveBeenCalledWith('https://curiosa.io/decks/abc')
  })

  it('finds decks by name and by how they play, and picks one', async () => {
    const onPickDeck = vi.fn()
    render(<Harness onLoadUrl={vi.fn()} onPickDeck={onPickDeck} />)
    const input = screen.getByRole('combobox')
    fireEvent.change(input, { target: { value: 'hot' } })
    expect(await screen.findByText('Hot Springs')).toBeInTheDocument()
    fireEvent.click(screen.getByText(/Find decks that play like/))
    expect(await screen.findByText('Sky Castle')).toBeInTheDocument()
    fireEvent.click(screen.getByText('Sky Castle'))
    await waitFor(() => expect(onPickDeck).toHaveBeenCalledWith(expect.objectContaining({ deck_id: 'd2' })))
  })
})
