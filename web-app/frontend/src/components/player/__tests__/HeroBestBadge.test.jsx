import { describe, it, expect, afterEach } from 'vitest'
import { within } from '@testing-library/react'
import { screen, renderWithRouter } from '@/test/test-utils'
import PlayerHeader from '../PlayerHeader'
import { resetAvatarHonoursCache } from '../AvatarHonours'
import { resetPaperFinishesCache } from '../PaperFinishes'
import { resetBracketMarksCache } from '../BracketMarks'
import { resetAvatarFilesCache, resetEventAvatarBadgesCache } from '../EventAvatarBadges'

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
  resetAvatarFilesCache()
  resetAvatarHonoursCache()
  resetPaperFinishesCache()
  resetBracketMarksCache()
  resetEventAvatarBadgesCache()
})

describe('hero card badges', () => {
  it('lines badges up on the trophy shelf, best first', () => {
    preload({
      honours: [{ place: 2, label: 'Top Ironclad', season: 'Gothic Season 8', avatar: 'Ironclad', title: 'x' }],
      finishes: [finish('Hex', 1, 'Winner'), finish('Cornerstone', 8, 'Top 8')],
    })
    renderWithRouter(<PlayerHeader {...base} />)
    const shelf = screen.getByRole('list', { name: 'Trophy shelf' })
    const order = within(shelf).getAllByRole('listitem').map((li) => li.textContent)
    // Winner beats a 2nd place honour
    expect(order[0]).toMatch(/Winner/)
    expect(order[1]).toMatch(/Top Ironclad/)
    expect(order[2]).toMatch(/Top 8/)
    expect(within(shelf).getByText('Winner').closest('a')).toHaveAttribute('href', '/top-8/Hex')
  })

  it('keeps a 1st place honour ahead of a Finalist', () => {
    preload({
      honours: [{ place: 1, label: 'Top Ironclad', season: 'Gothic Season 8', avatar: 'Ironclad', title: 'x' }],
      finishes: [finish('Hex', 2, 'Finalist')],
    })
    renderWithRouter(<PlayerHeader {...base} />)
    const order = within(screen.getByRole('list', { name: 'Trophy shelf' })).getAllByRole('listitem').map((li) => li.textContent)
    expect(order[0]).toMatch(/Top Ironclad/)
    expect(order[1]).toMatch(/Finalist/)
  })

  it('shows no shelf when there is nothing to put on it', () => {
    preload()
    renderWithRouter(<PlayerHeader {...base} limitedRuns={{ perfect_runs: 0, trophy_runs: 0 }} />)
    expect(screen.queryByRole('list', { name: 'Trophy shelf' })).toBeNull()
  })

  it('puts perfect Limited runs first on the shelf and opens the Limited tab', () => {
    preload({ finishes: [finish('Hex', 4, 'Top 4')] })
    let opened = false
    renderWithRouter(
      <PlayerHeader {...base} limitedRuns={{ perfect_runs: 3, trophy_runs: 7 }} onLimited={() => { opened = true }} />,
    )
    const order = within(screen.getByRole('list', { name: 'Trophy shelf' })).getAllByRole('listitem').map((li) => li.textContent)
    expect(order[0]).toBe('3Perfect runsLimited, finished 4-0')
    expect(order[1]).toMatch(/Top 4/)
    expect(order[2]).toBe('7Trophy runsLimited, 4 wins')
    screen.getByTestId('perfect-runs').click()
    expect(opened).toBe(true)
  })

  it('leaves out the perfect runs tile with none', () => {
    preload()
    renderWithRouter(<PlayerHeader {...base} limitedRuns={{ perfect_runs: 0, trophy_runs: 2 }} />)
    expect(screen.queryByTestId('perfect-runs')).toBeNull()
    expect(screen.getByTestId('trophy-runs')).toHaveTextContent('2Trophy runs')
  })

  it('says which bracket a postseason tile is from', () => {
    preload({
      marks: { best_label: 'Top 8', limited_best_label: 'Top 4', entries: [{ label: 'Top 8', name: 'Gothic Season 7 Postseason Bracket' }] },
    })
    renderWithRouter(<PlayerHeader {...base} />)
    expect(screen.getByText('Limited Postseason')).toBeInTheDocument()
    expect(screen.getByText('Gothic Season 7 Postseason Bracket')).toBeInTheDocument()
  })

  it('says where a paper finish placed instead of "Paper event"', () => {
    preload({
      finishes: [{ ...finish('Hex', 1, 'Winner'), players: 48 }, finish('Cornerstone', 6, 'Top 8')],
    })
    renderWithRouter(<PlayerHeader {...base} />)
    const shelf = screen.getByRole('list', { name: 'Trophy shelf' })
    expect(within(shelf).queryByText('Paper event')).toBeNull()
    expect(within(shelf).getByText('1st of 48 players')).toBeInTheDocument()
    expect(within(shelf).getByText('5th\u20138th place')).toBeInTheDocument()
  })

  it('names the cut and place of a big postseason bracket', () => {
    preload({
      marks: { best_label: 'Top cut', entries: [{ label: 'Top cut', placement: 9, size: 12, name: 'Gothic Season 5 Postseason Bracket' }] },
    })
    renderWithRouter(<PlayerHeader {...base} />)
    const shelf = screen.getByRole('list', { name: 'Trophy shelf' })
    expect(within(shelf).getByText('Top 16')).toBeInTheDocument()
    expect(within(shelf).getByText('9th\u201312th of 12 players')).toBeInTheDocument()
  })

  it('does not repeat a postseason finish imported as a paper event', () => {
    preload({
      marks: { best_label: 'Top 8', entries: [{ label: 'Top 8', name: 'Gothic Season 7 Postseason Bracket' }] },
      finishes: [finish('Gothic Season 7 Postseason Bracket', 5, 'Top 8')],
    })
    renderWithRouter(<PlayerHeader {...base} />)
    const shelf = screen.getByRole('list', { name: 'Trophy shelf' })
    expect(within(shelf).getAllByRole('listitem')).toHaveLength(1)
    expect(within(shelf).getByText('Postseason')).toBeInTheDocument()
  })

  it('puts the Avatar played behind each tile', async () => {
    resetAvatarFilesCache(['pathfinder.png', 'druid.png'])
    preload({
      marks: { best_label: 'Top 8', entries: [{ label: 'Top 8', name: 'Gothic Season 7 Postseason Bracket', avatar: 'Druid' }] },
      finishes: [{ ...finish('Hex', 2, 'Finalist'), avatar: 'Pathfinder' }],
    })
    renderWithRouter(
      <PlayerHeader {...base} limitedRuns={{ perfect_runs: 1, trophy_runs: 1, last_perfect: { avatar: 'Spellslinger', art_image: 'gothic-fireball-b-s.webp' } }} />,
    )
    const shelf = screen.getByRole('list', { name: 'Trophy shelf' })
    const [perfectTile, finalistTile, top8Tile] = within(shelf).getAllByRole('listitem')
    expect(within(perfectTile).getByTestId('tile-art').getAttribute('src')).toContain('/card-images/gothic-fireball-b-s.webp')
    expect((await within(finalistTile).findByTestId('tile-art')).getAttribute('src')).toContain('pathfinder')
    expect((await within(top8Tile).findByTestId('tile-art')).getAttribute('src')).toContain('druid')
  })
})
