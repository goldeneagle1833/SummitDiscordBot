import { describe, it, expect, vi } from 'vitest'
import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import MatchFilters, { unratedGamesNote } from '../MatchFilters'

const data = {
  options: {
    opponents: [{ id: '200', name: 'Geoffrey', games: 4 }, { id: '300', name: 'Bob', games: 1 }],
    avatars: ['Pathfinder'],
    opponent_avatars: ['Seer'],
  },
  active: {},
  ranked: { wins: 1, losses: 2 },
  casual: { wins: 0, losses: 0 },
}

describe('MatchFilters', () => {
  it('picks an opponent and remembers their name', async () => {
    const onChange = vi.fn()
    render(<MatchFilters filters={{}} data={data} onChange={onChange} />)
    await userEvent.selectOptions(screen.getByLabelText('Opponent'), '200')
    expect(onChange).toHaveBeenCalledWith({ opponent: '200', opponentName: 'Geoffrey' })
  })

  it('shows the record for the filtered games and clears', async () => {
    const onChange = vi.fn()
    render(<MatchFilters filters={{ opponent: '200', opponentName: 'Geoffrey' }} data={data} onChange={onChange} />)
    expect(screen.getByTestId('filter-record')).toHaveTextContent('Ranked: 1W - 2L (33.3%)')
    await userEvent.click(screen.getByRole('button', { name: 'Clear filters' }))
    expect(onChange).toHaveBeenCalledWith({})
  })

  it('keeps a picked opponent who has no games in this period', () => {
    const empty = { ...data, options: { opponents: [], avatars: [], opponent_avatars: [] } }
    render(<MatchFilters filters={{ opponent: '200', opponentName: 'Geoffrey' }} data={empty} onChange={() => {}} />)
    expect(screen.getByLabelText('Opponent')).toHaveDisplayValue('Geoffrey')
  })

  it('filters to games on the draw', async () => {
    const onChange = vi.fn()
    render(<MatchFilters filters={{}} data={data} onChange={onChange} />)
    await userEvent.selectOptions(screen.getByLabelText('Play/Draw'), 'draw')
    expect(onChange).toHaveBeenCalledWith({ play_draw: 'draw' })
  })

  it('hides the card filter when the viewer may not see card data', () => {
    render(<MatchFilters filters={{}} data={data} onChange={() => {}} />)
    expect(screen.queryByLabelText('Card played')).toBeNull()
  })

  it('filters to games where a card was played', async () => {
    const onChange = vi.fn()
    const withCards = { ...data, options: { ...data.options, cards: [{ name: 'Desert', games: 3 }], card_games: 5 } }
    render(<MatchFilters filters={{}} data={withCards} onChange={onChange} />)
    await userEvent.type(screen.getByLabelText('Card played'), 'desert')
    expect(onChange).toHaveBeenCalledWith({ card: 'Desert' })
  })

  it('clears the card filter when the box is emptied', async () => {
    const onChange = vi.fn()
    const withCards = { ...data, options: { ...data.options, cards: [{ name: 'Desert', games: 3 }], card_games: 5 } }
    render(<MatchFilters filters={{ card: 'Desert' }} data={withCards} onChange={onChange} />)
    expect(screen.getByText(/only counts games with card data/)).toHaveTextContent('5 games in this period')
    await userEvent.clear(screen.getByLabelText('Card played'))
    expect(onChange).toHaveBeenCalledWith({})
  })

  it('shows Lavamancer and Frostmage and the precon record when precon games are added', () => {
    const withPrecon = {
      ...data,
      options: { ...data.options, avatars: ['Lavamancer', 'Pathfinder'], opponent_avatars: ['Frostmage', 'Seer'] },
      precon: { wins: 2, losses: 1 },
    }
    render(<MatchFilters filters={{ avatar: 'Lavamancer' }} data={withPrecon} onChange={() => {}} />)
    expect(screen.getByRole('option', { name: 'Lavamancer' })).toBeInTheDocument()
    expect(screen.getByRole('option', { name: 'Frostmage' })).toBeInTheDocument()
    expect(screen.getByTestId('filter-record')).toHaveTextContent('Precon: 2W - 1L (66.7%)')
  })
})

describe('MatchFilters game type', () => {
  it('filters to casual games and shows only the casual record', async () => {
    const onChange = vi.fn()
    const { rerender } = render(<MatchFilters filters={{}} data={data} onChange={onChange} />)
    await userEvent.selectOptions(screen.getByLabelText('Type'), 'casual')
    expect(onChange).toHaveBeenCalledWith({ game_type: 'casual' })

    rerender(<MatchFilters filters={{ game_type: 'casual' }} data={{ ...data, casual: { wins: 2, losses: 0 } }} onChange={onChange} />)
    const record = screen.getByTestId('filter-record')
    expect(record).toHaveTextContent('Casual: 2W - 0L (100%)')
    expect(record).not.toHaveTextContent('Ranked')
  })
})

describe('MatchFilters Unranked type', () => {
  it('filters to Competitive Unranked games and shows only their record', async () => {
    const onChange = vi.fn()
    const { rerender } = render(<MatchFilters filters={{}} data={data} onChange={onChange} />)
    await userEvent.selectOptions(screen.getByLabelText('Type'), 'unranked')
    expect(onChange).toHaveBeenCalledWith({ game_type: 'unranked' })

    rerender(<MatchFilters filters={{ game_type: 'unranked' }} data={{ ...data, unranked: { wins: 3, losses: 1 } }} onChange={onChange} />)
    const record = screen.getByTestId('filter-record')
    expect(record).toHaveTextContent('Unranked: 3W - 1L (75%)')
    expect(record).not.toHaveTextContent('Ranked:')
    expect(record).not.toHaveTextContent('Casual')
  })

  it('says which games do not affect ratings', () => {
    expect(unratedGamesNote({ casual: { wins: 1, losses: 0 } })).toBe('Casual games do not affect ratings.')
    expect(unratedGamesNote({ unranked: { wins: 0, losses: 2 } })).toBe('Unranked games do not affect ratings.')
    expect(unratedGamesNote({ casual: { wins: 1, losses: 0 }, unranked: { wins: 1, losses: 0 } }))
      .toBe('Casual and Unranked games do not affect ratings.')
    expect(unratedGamesNote({ casual: { wins: 0, losses: 0 } })).toBeUndefined()
    expect(unratedGamesNote({ dragonlord: { wins: 2, losses: 1 } }))
      .toBe('Dragonlord Only games count only for the Dragonlord ladder.')
    expect(unratedGamesNote({
      casual: { wins: 1, losses: 0 }, unranked: { wins: 1, losses: 0 }, dragonlord: { wins: 0, losses: 1 },
    })).toBe('Casual and Unranked games do not affect ratings. Dragonlord Only games count only for the Dragonlord ladder.')
  })
})
