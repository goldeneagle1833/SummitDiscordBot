import { describe, it, expect, vi } from 'vitest'
import { fireEvent, waitFor } from '@testing-library/react'
import { screen, renderWithRouter } from '@/test/test-utils'
import PlayerHeader from '../PlayerHeader'
import ShowcaseModal from '../ShowcaseModal'
import { heroThemeStyle, themeElements } from '../elementTheme'

vi.mock('@/api/players', () => ({
  getRivalOptions: vi.fn(() => Promise.resolve({ players: [] })),
  setShowcase: vi.fn(() => Promise.resolve({ success: true })),
}))
import { setShowcase } from '@/api/players'

const base = {
  data: { name: 'Alice' },
  playerId: '1',
  eventFilter: 'lifetime',
  pastEvents: [],
  onEventChange: () => {},
  canSeeLifetime: true,
}

describe('element-themed profiles', () => {
  it('looks exactly as before with no elements picked', () => {
    renderWithRouter(<PlayerHeader {...base} />)
    const card = screen.getByRole('region', { name: 'Player' })
    expect(card.getAttribute('style')).toBeNull()
    expect(screen.queryByLabelText('Favorite elements')).toBeNull()
    expect(screen.queryByTestId('element-ring')).toBeNull()
    expect(heroThemeStyle([])).toBeUndefined()
  })

  it('shows the picked elements and themes the card', () => {
    renderWithRouter(<PlayerHeader {...base} elements={['Water', 'Fire']} />)
    const card = screen.getByRole('region', { name: 'Player' })
    expect(card.dataset.elements).toBe('Fire Water')
    expect(card.getAttribute('style')).toContain('border-color: transparent')
    expect(heroThemeStyle(['Fire', 'Water']).background.match(/radial-gradient/g)).toHaveLength(2)
    expect(screen.getByText('Fire')).toBeInTheDocument()
    expect(screen.getByText('Water')).toBeInTheDocument()
    expect(screen.getByTestId('element-ring')).toBeInTheDocument()
  })

  it('ignores names that are not elements', () => {
    expect(themeElements(['Void', 'Earth'])).toEqual(['Earth'])
  })

  it('saves the elements picked in the showcase editor', async () => {
    renderWithRouter(
      <ShowcaseModal playerId="1" current={{ elements: ['Air'] }} focus="elements" onClose={() => {}} />,
    )
    expect(screen.getByRole('button', { name: 'Air' })).toHaveAttribute('aria-pressed', 'true')
    fireEvent.click(screen.getByRole('button', { name: 'Earth' }))
    fireEvent.click(screen.getByRole('button', { name: 'Save' }))
    await waitFor(() => expect(setShowcase).toHaveBeenCalled())
    expect(setShowcase.mock.calls[0][1].elements).toEqual(['Air', 'Earth'])
  })
})
