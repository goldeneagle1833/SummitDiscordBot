import { describe, it, expect, vi } from 'vitest'
import { render, screen, fireEvent } from '@testing-library/react'
import CardBrowser from '../CardBrowser'

const cards = [
  { name: 'Sparkmage', type: 'Avatar' },
  { name: 'Dragonlord', type: 'Avatar' },
  { name: 'Pit Vipers', type: 'Minion', cost: 2 },
]

describe('CardBrowser Avatar Set button', () => {
  it('shows Set on Avatars (not − / +) and marks the current Avatar', () => {
    const onSetAvatar = vi.fn()
    render(<CardBrowser allCards={cards} countOf={() => 0} onAdd={vi.fn()} onRemove={vi.fn()} avatarName="Sparkmage" onSetAvatar={onSetAvatar} />)
    expect(screen.getByRole('button', { name: 'Sparkmage is your Avatar' })).toHaveTextContent('✓ Avatar')
    fireEvent.click(screen.getByRole('button', { name: 'Set Dragonlord as your Avatar' }))
    expect(onSetAvatar).toHaveBeenCalledWith(cards[1])
    expect(screen.queryByRole('button', { name: 'Add one Sparkmage' })).toBeNull()
    expect(screen.getByRole('button', { name: 'Add one Pit Vipers' })).toBeInTheDocument()
  })
})
