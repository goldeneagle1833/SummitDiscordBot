import { describe, it, expect, vi } from 'vitest'
import { render, screen, fireEvent, within } from '@testing-library/react'
import { MemoryRouter } from 'react-router-dom'
import MatchHistoryTable from '../MatchHistoryTable'
import { winChance, changeReason, odds } from '../RatingChangeExplainer'

// The lifetime row is behind the lifetime_avatar_ratings pilot; on here
vi.mock('@/hooks/useLifetimeAvatarPilot', () => ({ default: () => true }))

const base = {
  match_id: 1, opponent: 'Bob', opponent_id: '2', date: '2026-12-20 12:00:00',
  match_type: 'ranked', match_source: 'bot', player_avatar: 'Witch', opponent_avatar: 'Imposter',
}

const renderTable = (matches, props = {}) => render(
  <MemoryRouter><MatchHistoryTable title="Match History" matches={matches} playerId="1" {...props} /></MemoryRouter>
)

describe('rating change explainer', () => {
  it('win chance follows the rating gap', () => {
    expect(winChance(1500, 1500)).toBeCloseTo(0.5)
    expect(winChance(1500, 1700)).toBeLessThan(0.3)
    expect(winChance(null, 1500)).toBeNull()
  })

  it('tags favored, underdog and even', () => {
    expect(odds({ rating_before: 1700, opponent_rating: 1500 })).toBe('You were favored')
    expect(odds({ rating_before: 1500, opponent_rating: 1700 })).toBe('You were the underdog')
    expect(odds({ rating_before: 1600, opponent_rating: 1610 })).toBe('Even match')
  })

  it('names upsets and expected results', () => {
    expect(changeReason({ result: 'Loss', rating_before: 1700, opponent_rating: 1450 })).toMatch(/lower-rated.*Upsets cost/)
    expect(changeReason({ result: 'Win', rating_before: 1450, opponent_rating: 1700 })).toMatch(/higher-rated.*Upsets earn/)
    expect(changeReason({ result: 'Loss', opponent_rating_provisional: true })).toMatch(/first 8 games/)
  })

  it('shows the opponent rating and odds tag, and explains on tap', () => {
    renderTable([{ ...base, result: 'Loss', elo_change: -22, rating_before: 1620, rating_after: 1598, opponent_rating: 1512 }])
    expect(screen.getByTestId('opponent-rating')).toHaveTextContent('Rating 1512')
    expect(screen.queryByTestId('rating-before-after')).toBeNull()
    expect(screen.getByTestId('odds-tag')).toHaveTextContent('You were favored')
    expect(screen.queryByText(/% win chance/)).toBeNull()
    fireEvent.click(screen.getByTestId('rating-change'))
    const dialog = screen.getByRole('dialog', { name: 'Rating change explained' })
    expect(within(dialog).getByText('Why -22?')).toBeInTheDocument()
    expect(within(dialog).getByText(/about 65%/)).toBeInTheDocument()
    expect(within(dialog).getByText(/Upsets cost the most/)).toBeInTheDocument()
  })

  it('shows Provisional for a new opponent', () => {
    renderTable([{ ...base, result: 'Win', elo_change: 10, opponent_rating_provisional: true }])
    expect(screen.getByTestId('opponent-rating')).toHaveTextContent('Rating: Provisional')
    expect(screen.queryByTestId('odds-tag')).toBeNull()
  })

  it('header ? opens the general rules', () => {
    renderTable([{ ...base, result: 'Win', elo_change: 10 }])
    fireEvent.click(screen.getByLabelText('How the rating number works'))
    expect(screen.getByText('How the rating number works')).toBeInTheDocument()
    expect(screen.getByText(/The rating gap matters most/)).toBeInTheDocument()
  })

  it('keeps Casual and Limited numbers plain', () => {
    renderTable([{ ...base, match_type: 'limited', result: 'Win', elo_change: 12 }])
    expect(screen.queryByTestId('rating-change')).toBeNull()
    expect(screen.getByText('+12')).toBeInTheDocument()
  })

  it('can turn the help off', () => {
    renderTable([{ ...base, result: 'Win', elo_change: 12 }], { ratingHelp: false })
    expect(screen.queryByLabelText('How the rating number works')).toBeNull()
    expect(screen.queryByTestId('rating-change')).toBeNull()
  })

  it('shows the lifetime Avatar change for the game', () => {
    renderTable([{
      ...base, result: 'Loss', elo_change: -22, rating_before: 1600, rating_after: 1578, opponent_rating: 1490,
      lifetime_avatar_change: -14, lifetime_avatar_before: 1710, lifetime_avatar_after: 1696,
    }])
    fireEvent.click(screen.getByTestId('rating-change'))
    const row = screen.getByTestId('lifetime-avatar-change')
    expect(row).toHaveTextContent('Lifetime Witch rating')
    expect(row).toHaveTextContent('1710 → 1696 (-14)')
  })
})
