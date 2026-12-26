import { describe, it, expect, afterEach } from 'vitest'
import { within } from '@testing-library/react'
import { screen, renderWithRouter } from '@/test/test-utils'
import PlayerHeader from '../PlayerHeader'
import { resetAvatarHonoursCache } from '../AvatarHonours'
import { resetPaperFinishesCache } from '../PaperFinishes'
import { resetBracketMarksCache } from '../BracketMarks'
import { resetEventAvatarBadgesCache } from '../EventAvatarBadges'

const base = {
  data: { name: 'Jack' },
  playerId: '1',
  eventFilter: 'lifetime',
  pastEvents: [],
  onEventChange: () => {},
  canSeeLifetime: true,
}

const finish = (folder, place, label) => ({
  folder, event: folder, place, label, title: `${label} · ${folder}`, event_date: '2026-11-21',
})

function preload({ honours = [], finishes = [], marks = null } = {}) {
  resetAvatarHonoursCache({ 1: honours })
  resetPaperFinishesCache({ 1: finishes })
  resetBracketMarksCache(marks ? { 1: marks } : {})
  resetEventAvatarBadgesCache({})
}

afterEach(() => {
  resetAvatarHonoursCache()
  resetPaperFinishesCache()
  resetBracketMarksCache()
  resetEventAvatarBadgesCache()
})

describe('hero card badges', () => {
  it('puts the best badge next to the name, whatever kind it is', () => {
    preload({
      honours: [{ place: 2, label: 'Top Ironclad', season: 'Gothic Season 8', avatar: 'Ironclad', title: 'x' }],
      finishes: [finish('Hex', 1, 'Winner'), finish('Cornerstone', 8, 'Top 8')],
    })
    renderWithRouter(<PlayerHeader {...base} />)
    const rest = screen.getByRole('list', { name: 'More badges' })
    // Winner beats a 2nd place honour, so it moves up; the honour drops to the row below
    expect(within(rest).queryByText('Winner')).toBeNull()
    expect(screen.getByText('Winner')).toBeInTheDocument()
    const order = within(rest).getAllByRole('listitem').map((li) => li.textContent)
    expect(order[0]).toMatch(/Top Ironclad/)
    expect(order[1]).toMatch(/Top 8/)
  })

  it('keeps a 1st place honour on top of a Finalist', () => {
    preload({
      honours: [{ place: 1, label: 'Top Ironclad', season: 'Gothic Season 8', avatar: 'Ironclad', title: 'x' }],
      finishes: [finish('Hex', 2, 'Finalist')],
    })
    renderWithRouter(<PlayerHeader {...base} />)
    const rest = screen.getByRole('list', { name: 'More badges' })
    expect(within(rest).getByText('Finalist')).toBeInTheDocument()
    expect(within(rest).queryByText('Top Ironclad')).toBeNull()
  })

  it('shows a lone badge with no second row', () => {
    preload({ finishes: [finish('Hex', 4, 'Top 4')] })
    renderWithRouter(<PlayerHeader {...base} />)
    expect(screen.getByText('Top 4')).toBeInTheDocument()
    expect(screen.queryByRole('list', { name: 'More badges' })).toBeNull()
  })

  it('shows perfect Limited runs under Achievements and opens the Limited tab', async () => {
    preload()
    let opened = false
    renderWithRouter(
      <PlayerHeader {...base} limitedRuns={{ perfect_runs: 3, trophy_runs: 7 }} onLimited={() => { opened = true }} />,
    )
    const chip = screen.getByTestId('perfect-runs')
    expect(chip).toHaveTextContent('3Perfect runsLimited 4-0')
    expect(chip).toHaveAttribute('title', '3 Limited runs finished 4-0 (7 trophy runs with 4 wins)')
    expect(screen.getByText('Achievements')).toBeInTheDocument()
    chip.click()
    expect(opened).toBe(true)
  })

  it('hides the perfect runs chip with none', () => {
    preload()
    renderWithRouter(<PlayerHeader {...base} limitedRuns={{ perfect_runs: 0, trophy_runs: 2 }} />)
    expect(screen.queryByTestId('perfect-runs')).toBeNull()
    expect(screen.queryByText('Achievements')).toBeNull()
  })

  it('does not repeat a postseason finish imported as a paper event', () => {
    preload({
      marks: { best_label: 'Top 8', entries: [{ label: 'Top 8', name: 'Gothic Season 7 Postseason Bracket' }] },
      finishes: [finish('Gothic Season 7 Postseason Bracket', 5, 'Top 8')],
    })
    renderWithRouter(<PlayerHeader {...base} />)
    expect(screen.getAllByText('Top 8')).toHaveLength(1)
    expect(screen.queryByText('Gothic Season 7 Postseason Bracket')).toBeNull()
  })
})
