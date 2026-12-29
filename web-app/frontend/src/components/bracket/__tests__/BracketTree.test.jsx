import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest'
import { screen, fireEvent } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { renderWithRouter } from '@/test/test-utils'
import BracketTree from '../BracketTree'

// Desktop width by default (the phone round view has its own tests)
const setBracketViewport = (wide) => {
  window.matchMedia = vi.fn().mockImplementation((query) => ({
    matches: query.includes('min-width: 768px') ? wide : false,
    media: query,
    addEventListener: vi.fn(),
    removeEventListener: vi.fn(),
  }))
}
beforeEach(() => setBracketViewport(true))
afterEach(() => { delete window.matchMedia })


function match(overrides = {}) {
  return {
    match_no: 1,
    round: 1,
    round_title: 'Round 1',
    position: 1,
    state: 'pending',
    playable: true,
    p1_seed: 1,
    p1_name: 'One',
    p1_user_id: 'u1',
    p2_seed: 8,
    p2_name: 'Eight',
    p2_user_id: 'u8',
    ...overrides,
  }
}

const rounds = (matches) => [{ round: 1, title: 'Round 1', matches }]

describe('BracketTree', () => {
  it('renders both players with their seeds', () => {
    renderWithRouter(<BracketTree rounds={rounds([match()])} />)
    expect(screen.getByText('One')).toBeInTheDocument()
    expect(screen.getByText('Eight')).toBeInTheDocument()
    expect(screen.getByText('8')).toBeInTheDocument()
  })

  it('links players to their profile', () => {
    renderWithRouter(<BracketTree rounds={rounds([match()])} />)
    expect(screen.getByText('One').closest('a')).toHaveAttribute('href', '/player/u1')
  })

  it('shows a waiting slot when the opponent is undecided', () => {
    renderWithRouter(
      <BracketTree rounds={rounds([match({ p2_seed: null, p2_name: null, playable: false })])} />,
    )
    expect(screen.getByText('TBD')).toBeInTheDocument()
  })

  it('strikes through the loser of a finished match', () => {
    renderWithRouter(
      <BracketTree
        rounds={rounds([match({ state: 'complete', winner_seed: 1, winner_user_id: 'u1' })])}
      />,
    )
    // The loser's name is struck through; the winner's row is highlighted.
    expect(screen.getByText('Eight').className).toContain('line-through')
    expect(screen.getByText('One').closest('div').className).toContain('font-semibold')
  })

  it('offers a report button only to a player in the match', async () => {
    const onReport = vi.fn()
    renderWithRouter(
      <BracketTree rounds={rounds([match({ viewer_can_report: true })])} onReport={onReport} />,
    )
    await userEvent.click(screen.getByRole('button', { name: /report result/i }))
    expect(onReport).toHaveBeenCalledWith(expect.objectContaining({ match_no: 1 }))
  })

  it('hides the report button from everyone else', () => {
    renderWithRouter(<BracketTree rounds={rounds([match()])} />)
    expect(screen.queryByRole('button', { name: /report result/i })).not.toBeInTheDocument()
  })

  it('offers confirm and dispute to the opponent of a reported match', async () => {
    const onConfirm = vi.fn()
    renderWithRouter(
      <BracketTree
        rounds={rounds([
          match({ state: 'reported', reported_winner_id: 'u1', viewer_can_confirm: true }),
        ])}
        onConfirm={onConfirm}
      />,
    )

    await userEvent.click(screen.getByRole('button', { name: 'Confirm' }))
    expect(onConfirm).toHaveBeenCalledWith(expect.objectContaining({ match_no: 1 }), true)

    await userEvent.click(screen.getByRole('button', { name: 'Dispute' }))
    expect(onConfirm).toHaveBeenCalledWith(expect.objectContaining({ match_no: 1 }), false)
  })

  it('tells bystanders a result is awaiting confirmation', () => {
    renderWithRouter(
      <BracketTree rounds={rounds([match({ state: 'reported', reported_winner_id: 'u1' })])} />,
    )
    expect(screen.getByText('Awaiting confirmation')).toBeInTheDocument()
    expect(screen.getByText('reported')).toBeInTheDocument()
  })

  it('gives admins win and reset controls', async () => {
    const onAdminAction = vi.fn()
    const { rerender } = renderWithRouter(
      <BracketTree rounds={rounds([match()])} isAdmin onAdminAction={onAdminAction} />,
    )
    await userEvent.click(screen.getByTitle('Give the win to Eight'))
    expect(onAdminAction).toHaveBeenCalledWith('result', expect.any(Object), 'u8')

    rerender(
      <BracketTree
        rounds={rounds([match({ state: 'complete', winner_seed: 1, winner_user_id: 'u1' })])}
        isAdmin
        onAdminAction={onAdminAction}
      />,
    )
    await userEvent.click(screen.getByRole('button', { name: 'Reset' }))
    expect(onAdminAction).toHaveBeenCalledWith('reset', expect.any(Object))
  })

  it('tags a player who advanced on a bye', () => {
    renderWithRouter(
      <BracketTree
        rounds={rounds([match({ p1_from_bye: true, p2_name: null, p2_seed: null })])}
      />,
    )
    expect(screen.getByText('bye')).toBeInTheDocument()
    expect(screen.getByText('bye')).toHaveAttribute(
      'title',
      'Advanced on a first-round bye',
    )
  })

  it('swaps two players when one name is dropped on another', () => {
    const onSwap = vi.fn()
    renderWithRouter(<BracketTree rounds={rounds([match()])} onSwap={onSwap} />)

    const store = {}
    const dataTransfer = {
      setData: (_, value) => {
        store.value = value
      },
      getData: () => store.value,
    }

    fireEvent.dragStart(screen.getByText('One'), { dataTransfer })
    fireEvent.drop(screen.getByText('Eight'), { dataTransfer })

    expect(onSwap).toHaveBeenCalledWith(1, 8)
  })

  it('ignores a name dropped on itself', () => {
    const onSwap = vi.fn()
    renderWithRouter(<BracketTree rounds={rounds([match()])} onSwap={onSwap} />)

    const store = {}
    const dataTransfer = {
      setData: (_, value) => {
        store.value = value
      },
      getData: () => store.value,
    }

    fireEvent.dragStart(screen.getByText('One'), { dataTransfer })
    fireEvent.drop(screen.getByText('One'), { dataTransfer })

    expect(onSwap).not.toHaveBeenCalled()
  })

  it('keeps a seat that can no longer move out of a swap', () => {
    const onSwap = vi.fn()
    renderWithRouter(
      <BracketTree
        rounds={rounds([
          match(),
          match({
            match_no: 2,
            p1_seed: 4,
            p1_name: 'Four',
            p1_user_id: 'u4',
            p2_seed: 5,
            p2_name: 'Five',
            p2_user_id: 'u5',
            p1_movable: false,
            p2_movable: false,
          }),
        ])}
        onSwap={onSwap}
      />,
    )

    const store = {}
    const dataTransfer = {
      setData: (_, value) => {
        store.value = value
      },
      getData: () => store.value,
    }

    expect(screen.getByText('Four').closest('[draggable]')).toBeNull()
    fireEvent.dragStart(screen.getByText('One'), { dataTransfer })
    fireEvent.drop(screen.getByText('Four'), { dataTransfer })
    expect(onSwap).not.toHaveBeenCalled()
  })

  it('does not make names draggable without a swap handler', () => {
    renderWithRouter(<BracketTree rounds={rounds([match()])} />)
    // Names stay profile links when the tree is not being arranged.
    expect(screen.getByText('One').closest('a')).toHaveAttribute('href', '/player/u1')
  })

  it('shows each player profile picture', () => {
    const { container } = renderWithRouter(
      <BracketTree
        rounds={rounds([match()])}
        avatars={{ u1: 'https://cdn.example/u1.png' }}
      />,
    )
    const images = [...container.querySelectorAll('img')]
    expect(images).toHaveLength(1)
    expect(images[0]).toHaveAttribute('src', 'https://cdn.example/u1.png')
  })

  it('counts how far a round has got', () => {
    renderWithRouter(
      <BracketTree
        rounds={[
          {
            round: 1,
            title: 'Semifinals',
            matches: [
              match({ state: 'complete', winner_seed: 1 }),
              match({ match_no: 2 }),
            ],
          },
        ]}
      />,
    )
    expect(screen.getByText('1/2 done')).toBeInTheDocument()
  })

  it('offers the table only to a player whose decks are both in', async () => {
    const onOpenTable = vi.fn()
    renderWithRouter(
      <BracketTree
        rounds={rounds([match({ viewer_is_player: true, viewer_can_open_table: true, decks_missing: [] })])}
        onOpenTable={onOpenTable}
      />,
    )

    await userEvent.click(screen.getByRole('button', { name: /open table on play sorcery online/i }))
    expect(onOpenTable).toHaveBeenCalledWith(expect.objectContaining({ match_no: 1 }))
  })

  it('explains when a decklist is holding the table up', () => {
    renderWithRouter(
      <BracketTree
        rounds={rounds([
          match({ viewer_is_player: true, viewer_can_open_table: false, decks_missing: ['Eight'] }),
        ])}
      />,
    )
    expect(screen.getByText(/Table opens once Eight submit a decklist/)).toBeInTheDocument()
    expect(
      screen.queryByRole('button', { name: /open table on play sorcery online/i }),
    ).not.toBeInTheDocument()
  })

  it('shows a player their own seat link once the table exists', () => {
    renderWithRouter(
      <BracketTree
        rounds={rounds([
          match({
            viewer_is_player: true,
            viewer_table_url: 'https://playsorceryonline.com/play?m=seat-1',
          }),
        ])}
      />,
    )
    expect(screen.getByText('Join your table')).toHaveAttribute(
      'href',
      'https://playsorceryonline.com/play?m=seat-1',
    )
  })

  it('offers nothing table-shaped to a bystander', () => {
    renderWithRouter(<BracketTree rounds={rounds([match()])} />)
    expect(screen.queryByText('Join your table')).not.toBeInTheDocument()
    expect(
      screen.queryByRole('button', { name: /open table on play sorcery online/i }),
    ).not.toBeInTheDocument()
  })

  it('links a replay, flagging one that is not public yet', () => {
    const { rerender } = renderWithRouter(
      <BracketTree
        rounds={rounds([
          match({ replay_url: 'https://playsorceryonline.com/replay/a', replay_public: false }),
        ])}
      />,
    )
    expect(screen.getByText(/hidden until the bracket ends/)).toBeInTheDocument()

    rerender(
      <BracketTree
        rounds={rounds([
          match({ replay_url: 'https://playsorceryonline.com/replay/a', replay_public: true }),
        ])}
      />,
    )
    expect(screen.queryByText(/hidden until the bracket ends/)).not.toBeInTheDocument()
    expect(screen.getByText(/Watch replay/).closest('a')).toHaveAttribute(
      'href',
      'https://playsorceryonline.com/replay/a',
    )
  })

  it('lets an admin attach a replay', async () => {
    const onAdminAction = vi.fn()
    renderWithRouter(
      <BracketTree rounds={rounds([match()])} isAdmin onAdminAction={onAdminAction} />,
    )

    await userEvent.click(screen.getByRole('button', { name: 'Replay' }))
    await userEvent.type(
      screen.getByLabelText('Replay link for match 1'),
      'https://playsorceryonline.com/replay/x',
    )
    await userEvent.click(screen.getByRole('button', { name: 'Save' }))

    expect(onAdminAction).toHaveBeenCalledWith(
      'replay',
      expect.any(Object),
      'https://playsorceryonline.com/replay/x',
    )
  })

  it('lets an admin remove a replay', async () => {
    const onAdminAction = vi.fn()
    renderWithRouter(
      <BracketTree
        rounds={rounds([match({ replay_url: 'https://playsorceryonline.com/replay/a' })])}
        isAdmin
        onAdminAction={onAdminAction}
      />,
    )

    await userEvent.click(screen.getByRole('button', { name: 'Edit replay' }))
    await userEvent.click(screen.getByRole('button', { name: 'Remove' }))

    expect(onAdminAction).toHaveBeenCalledWith('clear-replay', expect.any(Object))
  })

  it('shows the lifetime elo each player took from a rated match', () => {
    renderWithRouter(
      <BracketTree
        rounds={rounds([
          match({
            state: 'complete',
            winner_seed: 1,
            winner_user_id: 'u1',
            elo_applied_at: '2026-09-18T12:00:00',
            winner_elo_change: 16,
            loser_elo_change: -16,
          }),
        ])}
      />,
    )
    expect(screen.getByText('+16')).toBeInTheDocument()
    expect(screen.getByText('-16')).toBeInTheDocument()
  })

  it('shows a plain W when a match was not rated', () => {
    renderWithRouter(
      <BracketTree
        rounds={rounds([match({ state: 'complete', winner_seed: 1, winner_user_id: 'u1' })])}
      />,
    )
    expect(screen.getByText('W')).toBeInTheDocument()
    expect(screen.queryByText(/^[+-]\d+$/)).not.toBeInTheDocument()
  })

  it('lays rounds out left to right', () => {
    renderWithRouter(
      <BracketTree
        rounds={[
          { round: 1, title: 'Semifinals', matches: [match()] },
          { round: 2, title: 'Finals', matches: [match({ match_no: 2 })] },
        ]}
      />,
    )
    const headings = screen.getAllByRole('heading')
    expect(headings.map((h) => h.textContent)).toEqual(['Semifinals', 'Finals'])
  })

  it('handles a bracket with no matches', () => {
    renderWithRouter(<BracketTree rounds={[]} />)
    expect(screen.getByText(/no matches yet/i)).toBeInTheDocument()
  })
})

describe('BracketTree following a player', () => {
  const path = [
    {
      round: 1,
      title: 'Semifinals',
      matches: [
        { match_no: 1, position: 1, state: 'complete', p1_seed: 1, p1_name: 'Ash', p2_seed: 4, p2_name: 'Dee', winner_seed: 1 },
        { match_no: 2, position: 2, state: 'complete', p1_seed: 2, p1_name: 'Bo', p2_seed: 3, p2_name: 'Cy', winner_seed: 3 },
      ],
    },
    {
      round: 2,
      title: 'Final',
      matches: [{ match_no: 3, position: 1, state: 'pending', playable: true, p1_seed: 1, p1_name: 'Ash', p2_seed: 3, p2_name: 'Cy' }],
    },
  ]

  const highlighted = () =>
    Array.from(document.querySelectorAll('[data-highlighted]')).map((el) => el.textContent)

  it('lights up every seat a player has on hover', () => {
    renderWithRouter(<BracketTree rounds={path} />)
    fireEvent.mouseEnter(screen.getAllByText('Ash')[0].closest('div'))
    const lit = highlighted()
    expect(lit).toHaveLength(2)
    expect(lit.every((text) => text.includes('Ash'))).toBe(true)

    fireEvent.mouseLeave(screen.getAllByText('Ash')[0].closest('div'))
    expect(highlighted()).toHaveLength(0)
  })

  it('pins the path on a tap until it is cleared', () => {
    renderWithRouter(<BracketTree rounds={path} />)
    const seat = screen.getAllByText('Cy')[0].closest('div')
    fireEvent.click(seat)
    fireEvent.mouseLeave(seat)
    expect(highlighted()).toHaveLength(2)
    expect(screen.getByText(/Following/)).toHaveTextContent('Following Cy')

    fireEvent.click(screen.getByRole('button', { name: 'clear' }))
    expect(highlighted()).toHaveLength(0)
  })

  it('stays out of the way while seats are being dragged', () => {
    renderWithRouter(<BracketTree rounds={path} onSwap={() => {}} />)
    fireEvent.mouseEnter(screen.getAllByText('Ash')[0].closest('div'))
    expect(highlighted()).toHaveLength(0)
    expect(screen.queryByText(/follow their path/)).not.toBeInTheDocument()
  })
})

describe('BracketTree on phones', () => {
  const three = [
    { round: 1, title: 'Quarterfinals', matches: [
      match({ match_no: 1, state: 'complete', winner_seed: 1, playable: false }),
      match({ match_no: 2, p1_seed: 4, p1_name: 'Four', p2_seed: 5, p2_name: 'Five', state: 'complete', winner_seed: 4, playable: false }),
    ] },
    { round: 2, title: 'Semifinals', matches: [
      match({ match_no: 3, round: 2, p1_seed: 1, p1_name: 'One', p2_seed: 4, p2_name: 'Four' }),
    ] },
    { round: 3, title: 'Final', matches: [
      match({ match_no: 4, round: 3, p1_seed: null, p1_name: null, p2_seed: null, p2_name: null, playable: false }),
    ] },
  ]

  it('opens on the round being played, one round at a time', () => {
    setBracketViewport(false)
    renderWithRouter(<BracketTree rounds={three} />)
    const nav = screen.getByRole('navigation', { name: 'Rounds' })
    expect(nav).toBeInTheDocument()
    expect(screen.getByRole('button', { name: /Semifinals/ })).toHaveAttribute('aria-current', 'true')
    expect(screen.queryByText('Five')).not.toBeInTheDocument()
  })

  it('switches rounds from the pills', async () => {
    setBracketViewport(false)
    renderWithRouter(<BracketTree rounds={three} />)
    await userEvent.click(screen.getByRole('button', { name: /Quarterfinals/ }))
    expect(screen.getByText('Five')).toBeInTheDocument()
  })

  it('keeps the full tree on desktop', () => {
    renderWithRouter(<BracketTree rounds={three} />)
    expect(screen.queryByRole('navigation', { name: 'Rounds' })).not.toBeInTheDocument()
    expect(screen.getByText('Five')).toBeInTheDocument()
  })
})
