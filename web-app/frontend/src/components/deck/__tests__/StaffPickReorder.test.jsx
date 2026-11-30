import { describe, it, expect, vi, beforeEach } from 'vitest'
import { render, screen, fireEvent, waitFor } from '@testing-library/react'
import StaffPickReorder from '../StaffPickReorder'

vi.mock('@/api/decks', () => ({
  adminReorderDecks: vi.fn(() => Promise.resolve({ ok: true })),
  adminResetDeckOrder: vi.fn(() => Promise.resolve({ ok: true })),
}))

import { adminReorderDecks, adminResetDeckOrder } from '@/api/decks'

const DECKS = [
  { deck_id: 'a', deck_name: 'Alpha', avatar_name: 'Seer' },
  { deck_id: 'b', deck_name: 'Beta', avatar_name: 'Sorcerer' },
  { deck_id: 'c', deck_name: 'Gamma', avatar_name: 'Druid' },
]

describe('StaffPickReorder', () => {
  beforeEach(() => vi.clearAllMocks())

  it('moves a deck with the arrows and saves the whole order', async () => {
    const onOrderChange = vi.fn()
    render(<StaffPickReorder decks={DECKS} onOrderChange={onOrderChange} onReload={vi.fn()} />)
    fireEvent.click(screen.getByLabelText('Move Gamma up'))
    expect(onOrderChange).toHaveBeenCalledWith(['a', 'c', 'b'])
    await waitFor(() => expect(adminReorderDecks).toHaveBeenCalledWith(['a', 'c', 'b']))
    expect(await screen.findByText('Saved')).toBeInTheDocument()
    expect(screen.getByLabelText('Move Alpha up')).toBeDisabled()
  })

  it('resets to newest first and reloads', async () => {
    const onReload = vi.fn()
    render(<StaffPickReorder decks={DECKS} onOrderChange={vi.fn()} onReload={onReload} />)
    fireEvent.click(screen.getByText('Reset to newest first'))
    await waitFor(() => expect(adminResetDeckOrder).toHaveBeenCalled())
    await waitFor(() => expect(onReload).toHaveBeenCalled())
  })

  it('reloads the saved order when a save fails', async () => {
    adminReorderDecks.mockRejectedValueOnce(new Error('The staff pick list changed. Reload and try again.'))
    const onReload = vi.fn()
    render(<StaffPickReorder decks={DECKS} onOrderChange={vi.fn()} onReload={onReload} />)
    fireEvent.click(screen.getByLabelText('Move Alpha down'))
    expect(await screen.findByText(/list changed/)).toBeInTheDocument()
    expect(onReload).toHaveBeenCalled()
  })
})
