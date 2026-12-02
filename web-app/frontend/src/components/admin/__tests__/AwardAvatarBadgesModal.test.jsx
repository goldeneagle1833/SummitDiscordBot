import { describe, it, expect, vi, beforeEach } from 'vitest'
import { render, screen, fireEvent, waitFor } from '@testing-library/react'
import { MemoryRouter } from 'react-router-dom'

const preview = {
  folder: 'Houston',
  event: 'Houston',
  source: 'top_cut',
  field_size: 8,
  awarded: [],
  avatars: [
    { avatar: 'Druid', place: 1, deck_id: 'dk1', finish: 'Winner', avatar_players: 4, status: 'linked', player: { user_id: '1', name: 'Duo' } },
    { avatar: 'Avatar of Air', place: 2, finish: 'Finalist', avatar_players: 1, status: 'unmatched', paper_name: 'Informant118', player: null },
    { avatar: 'Deathspeaker', place: 5, finish: 'Top 8', avatar_players: 1, status: 'linked', player: { user_id: '2', name: 'FRANEKSTEIN' } },
  ],
  others: [
    { avatar: 'Druid', place: 2, finish: 'Finalist', avatar_players: 4, status: 'linked', player: { user_id: '3', name: 'Ceej' } },
    { avatar: 'Druid', place: 3, finish: 'Top 4', avatar_players: 4, status: 'unmatched', paper_name: 'bubba', player: null },
  ],
}

const award = vi.fn()
const assign = vi.fn(() => Promise.resolve({ success: true }))
vi.mock('@/api/players', () => ({
  searchPlayers: vi.fn(() => Promise.resolve({ players: [{ user_id: '7', display_name: 'Real Duo' }] })),
}))
vi.mock('@/api/paperFinishes', () => ({
  assignPaperResult: (...args) => assign(...args),
  clearPaperResult: vi.fn(() => Promise.resolve({ success: true })),
  previewEventAvatarBadges: vi.fn(() => Promise.resolve(preview)),
  awardEventAvatarBadges: (...args) => award(...args),
  undoEventAvatarBadges: vi.fn(),
}))
vi.mock('@/api/cards', () => ({ getAvatarImageFiles: vi.fn(() => Promise.resolve([])) }))

import AwardAvatarBadgesModal from '../AwardAvatarBadgesModal'

describe('AwardAvatarBadgesModal', () => {
  beforeEach(() => award.mockReset())

  it('awards only the ticked avatars', async () => {
    award.mockResolvedValue({ ...preview, awarded: [{ avatar: 'Deathspeaker', user_id: '2' }] })
    render(<MemoryRouter><AwardAvatarBadgesModal folder="Houston" onClose={() => {}} /></MemoryRouter>)

    const druid = await screen.findByLabelText('Give the Druid badge')
    expect(druid).toBeChecked()
    expect(screen.getByLabelText('Give the Avatar of Air badge')).toBeDisabled()
    expect(screen.getByRole('button', { name: 'Award 2 badges' })).toBeEnabled()

    fireEvent.click(druid)
    fireEvent.click(screen.getByRole('button', { name: 'Award 1 badge' }))
    await waitFor(() => expect(award).toHaveBeenCalledWith('Houston', [{ avatar: 'Deathspeaker', user_id: '2' }]))
    expect(await screen.findByText('1 badge awarded.')).toBeInTheDocument()
    expect(screen.getByLabelText('Give the Druid badge')).not.toBeChecked()
  })

  it('lists the rest of the Top 8 unticked and can award them too', async () => {
    award.mockResolvedValue({ ...preview, awarded: [] })
    render(<MemoryRouter><AwardAvatarBadgesModal folder="Houston" onClose={() => {}} /></MemoryRouter>)

    const ceej = await screen.findByLabelText('Give Ceej a Druid badge')
    expect(ceej).not.toBeChecked()
    expect(screen.getByLabelText('Give bubba a Druid badge')).toBeDisabled()
    fireEvent.click(ceej)
    fireEvent.click(screen.getByRole('button', { name: 'Award 3 badges' }))
    await waitFor(() => expect(award).toHaveBeenCalledWith('Houston', [
      { avatar: 'Druid', user_id: '1' },
      { avatar: 'Deathspeaker', user_id: '2' },
      { avatar: 'Druid', user_id: '3' },
    ]))
  })

  it('cannot award with nothing ticked', async () => {
    render(<MemoryRouter><AwardAvatarBadgesModal folder="Houston" onClose={() => {}} /></MemoryRouter>)
    fireEvent.click(await screen.findByRole('button', { name: 'Tick all' }))
    expect(screen.getByRole('button', { name: 'Award 3 badges' })).toBeEnabled()
    fireEvent.click(screen.getByRole('button', { name: 'Untick all' }))
    expect(screen.getByRole('button', { name: 'Award 0 badges' })).toBeDisabled()
  })

  it('never ticks a best finisher without a winning record', async () => {
    const losingPreview = {
      ...preview,
      avatars: [
        ...preview.avatars,
        { avatar: 'Flamecaller', place: 147, finish: 'Top 256', wins: 4, losses: 5, draws: 0, avatar_players: 3, status: 'linked', eligible: false, winning_record: false, player: { user_id: '9', name: 'Paul' } },
      ],
      others: [],
    }
    const { previewEventAvatarBadges } = await import('@/api/paperFinishes')
    previewEventAvatarBadges.mockImplementationOnce(() => Promise.resolve(losingPreview))
    award.mockResolvedValue({ ...losingPreview, awarded: [] })
    render(<MemoryRouter><AwardAvatarBadgesModal folder="Houston" onClose={() => {}} /></MemoryRouter>)

    const flame = await screen.findByLabelText('Give the Flamecaller badge')
    expect(flame).not.toBeChecked()
    expect(flame).toBeDisabled()
    expect(screen.getByText(/No winning record, so no badge/)).toBeInTheDocument()
    fireEvent.click(screen.getByRole('button', { name: 'Award 2 badges' }))
    await waitFor(() => expect(award).toHaveBeenCalledWith('Houston', [
      { avatar: 'Druid', user_id: '1' },
      { avatar: 'Deathspeaker', user_id: '2' },
    ]))
  })

  it('changes the profile on an awarded row and moves the badge', async () => {
    const { previewEventAvatarBadges } = await import('@/api/paperFinishes')
    const awardedPreview = { ...preview, others: [], awarded: [{ avatar: 'Druid', user_id: '1' }] }
    const moved = {
      ...awardedPreview,
      avatars: [{ ...preview.avatars[0], status: 'assigned', player: { user_id: '7', name: 'Real Duo' } }, ...preview.avatars.slice(1)],
    }
    previewEventAvatarBadges
      .mockImplementationOnce(() => Promise.resolve(awardedPreview))
      .mockImplementationOnce(() => Promise.resolve(moved))
    award.mockResolvedValue({ ...moved, awarded: [{ avatar: 'Druid', user_id: '7' }] })
    assign.mockClear()
    render(<MemoryRouter><AwardAvatarBadgesModal folder="Houston" onClose={() => {}} /></MemoryRouter>)

    fireEvent.click((await screen.findAllByRole('button', { name: 'Change' }))[0])
    fireEvent.change(screen.getByPlaceholderText('Search Summit players...'), { target: { value: 'Real' } })
    fireEvent.click(await screen.findByRole('button', { name: 'Real Duo' }))
    await waitFor(() => expect(assign).toHaveBeenCalledWith('Houston', 'dk1', '7'))
    await waitFor(() => expect(award).toHaveBeenCalledWith('Houston', [{ avatar: 'Druid', user_id: '7' }]))
    expect(await screen.findByText('Druid badge moved to Real Duo.')).toBeInTheDocument()
  })
})
