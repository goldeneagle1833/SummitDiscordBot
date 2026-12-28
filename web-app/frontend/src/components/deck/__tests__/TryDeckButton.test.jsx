import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest'
import { render, screen, waitFor } from '@/test/test-utils'
import userEvent from '@testing-library/user-event'
import TryDeckButton from '../TryDeckButton'

vi.mock('@/api/decks', () => ({
  createPsoTable: vi.fn(),
}))
vi.mock('@/api/queue', () => ({
  getQueueStatus: vi.fn(),
  joinQueue: vi.fn(),
  leaveQueues: vi.fn(),
}))
vi.mock('@/utils/queueWatch', () => ({
  prepareQueueAlerts: vi.fn(),
  startQueueWatch: vi.fn(),
  stopQueueWatch: vi.fn(),
  queueTabName: () => 'summit_match_1',
}))
let mockAuth = null
const DISCORD_USER = { user_id: '111222333444555666', auth_provider: 'discord' }
vi.mock('@/context/AuthContext', () => ({
  useOptionalAuth: () => mockAuth,
}))

import { createPsoTable } from '@/api/decks'
import { getQueueStatus, joinQueue, leaveQueues } from '@/api/queue'
import { prepareQueueAlerts, startQueueWatch, stopQueueWatch } from '@/utils/queueWatch'

// Opens the Try this Deck box; the practice table button is inside it
async function openBox(props = {}) {
  render(<TryDeckButton deckId="deck123" {...props} />)
  await userEvent.click(screen.getByRole('button', { name: /Try this Deck/i }))
  return screen.findByRole('dialog')
}

async function practiceButton() {
  await openBox()
  return screen.getByRole('button', { name: /practice table/i })
}

const GAME_URL = 'https://playsorceryonline.com/?m=seat-token'
const INVITE_URL = 'https://playsorceryonline.com/?m=open-seat-token'

function mockTab() {
  return { closed: false, location: { replace: vi.fn() }, close: vi.fn() }
}

beforeEach(() => {
  vi.clearAllMocks()
  mockAuth = null
})

afterEach(() => {
  vi.restoreAllMocks()
})

describe('TryDeckButton', () => {
  it('renders the Try this Deck label', () => {
    render(<TryDeckButton deckId="deck123" />)
    expect(screen.getByRole('button', { name: /Try this Deck/i })).toBeInTheDocument()
  })

  it('opens the box with a queue and a practice table, and closes it', async () => {
    await openBox()
    expect(screen.getByText('Join a queue')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: /practice table/i })).toBeInTheDocument()
    expect(createPsoTable).not.toHaveBeenCalled()
    await userEvent.click(screen.getByRole('button', { name: 'Close' }))
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument()
  })

  it('opens a new tab and sends it to the provisioned table', async () => {
    const tab = mockTab()
    vi.spyOn(window, 'open').mockReturnValue(tab)
    createPsoTable.mockResolvedValue({ game_url: GAME_URL, invite_url: INVITE_URL })

    await userEvent.click(await practiceButton())

    expect(window.open).toHaveBeenCalledWith('', '_blank')
    await waitFor(() => expect(tab.location.replace).toHaveBeenCalledWith(GAME_URL))
    expect(createPsoTable).toHaveBeenCalledWith('deck123')
  })

  it('falls back to a link when the popup was blocked', async () => {
    vi.spyOn(window, 'open').mockReturnValue(null)
    createPsoTable.mockResolvedValue({ game_url: GAME_URL, invite_url: INVITE_URL })

    await userEvent.click(await practiceButton())

    const link = await screen.findByRole('link', { name: /Open your table/i })
    expect(link).toHaveAttribute('href', GAME_URL)
    expect(link).toHaveAttribute('target', '_blank')
  })

  it('closes the tab and shows the error when provisioning fails', async () => {
    const tab = mockTab()
    vi.spyOn(window, 'open').mockReturnValue(tab)
    createPsoTable.mockRejectedValue(new Error('Play Sorcery Online is not connected right now.'))

    await userEvent.click(await practiceButton())

    expect(await screen.findByText(/not connected right now/i)).toBeInTheDocument()
    expect(tab.close).toHaveBeenCalled()
    expect(tab.location.replace).not.toHaveBeenCalled()
  })

  it('offers the open seat as an invite link to copy', async () => {
    vi.spyOn(window, 'open').mockReturnValue(mockTab())
    const writeText = vi.fn().mockResolvedValue(undefined)
    Object.assign(navigator, { clipboard: { writeText } })
    createPsoTable.mockResolvedValue({ game_url: GAME_URL, invite_url: INVITE_URL })

    await userEvent.click(await practiceButton())

    const copyButton = await screen.findByRole('button', { name: /Copy invite link/i })
    await userEvent.click(copyButton)

    expect(writeText).toHaveBeenCalledWith(INVITE_URL)
    expect(await screen.findByRole('button', { name: /Invite link copied/i })).toBeInTheDocument()
  })

  it('shows no invite control when the open seat came back empty', async () => {
    vi.spyOn(window, 'open').mockReturnValue(mockTab())
    createPsoTable.mockResolvedValue({ game_url: GAME_URL, invite_url: null })

    await userEvent.click(await practiceButton())

    await waitFor(() => expect(createPsoTable).toHaveBeenCalled())
    expect(screen.queryByRole('button', { name: /invite link/i })).not.toBeInTheDocument()
  })

  it('does not fire a second request while one is in flight', async () => {
    vi.spyOn(window, 'open').mockReturnValue(mockTab())
    createPsoTable.mockReturnValue(new Promise(() => {}))

    const button = await practiceButton()
    await userEvent.click(button)

    // The accessible name stays (aria-label); only the visible
    // text switches while the request is in flight.
    await waitFor(() => expect(button).toBeDisabled())
    expect(button).toHaveTextContent(/Opening table/i)
    await userEvent.click(button, { pointerEventsCheck: 0 })
    expect(createPsoTable).toHaveBeenCalledTimes(1)
  })
})

const STATUS = {
  membership: 'member',
  account: 'discord',
  queues: [
    {
      type: 'ranked', label: 'Ranked', emoji: '', joined: false, waiting_count: 2, uses_page_deck: true,
      voice_options: true, voice_choices: ['voice', 'no_voice'], default_voice: 'voice', voice_flexible_supported: true,
    },
    {
      type: 'dragonlord', label: 'Dragonlord Only', joined: false, waiting_count: 0, uses_page_deck: true,
      required_avatar: 'Dragonlord', voice_options: false, voice_choices: [],
    },
    { type: 'limited', label: 'Limited', joined: false, uses_page_deck: false },
  ],
  result: null,
}

describe('TryDeckButton queue', () => {
  it('asks logged-out visitors to log in', async () => {
    mockAuth = { user: null, loading: false }
    await openBox()
    expect(screen.getByRole('link', { name: /Log in with Discord to join a queue/i })).toBeInTheDocument()
    expect(getQueueStatus).not.toHaveBeenCalled()
  })

  it.each([
    [{ user_id: 'google_123456789012345678901', auth_provider: 'google' }],
    [{ user_id: '4821937465019283', auth_provider: 'email' }],
  ])('only offers queues to Discord accounts', async (user) => {
    mockAuth = { user, loading: false }
    await openBox()
    expect(screen.getByText(/Queues are for Discord accounts/)).toBeInTheDocument()
    expect(screen.getByRole('link', { name: /Log in with Discord/i })).toHaveAttribute('href', expect.stringContaining('/auth/discord'))
    expect(getQueueStatus).not.toHaveBeenCalled()
  })

  it('lists the queues this deck can join and joins with the picked options', async () => {
    mockAuth = { user: DISCORD_USER, loading: false }
    getQueueStatus.mockResolvedValue(STATUS)
    joinQueue.mockResolvedValue({
      ...STATUS,
      queues: STATUS.queues.map((q) => (q.type === 'ranked' ? { ...q, joined: true } : q)),
    })
    await openBox({ avatarName: 'Sparkmage' })

    expect(await screen.findByRole('radio', { name: /Ranked/ })).toBeChecked()
    // Limited plays the drafted deck, so it is not offered here
    expect(screen.queryByRole('radio', { name: /Limited/ })).not.toBeInTheDocument()
    // A Dragonlord-only queue is shut for another Avatar's deck
    expect(screen.getByRole('radio', { name: /Dragonlord Only/ })).toBeDisabled()

    await userEvent.click(screen.getByRole('radio', { name: 'No voice' }))
    await userEvent.click(screen.getByRole('checkbox', { name: /Also OK with voice/i }))
    await userEvent.click(screen.getByRole('button', { name: 'Join Ranked' }))

    expect(joinQueue).toHaveBeenCalledWith({
      deckId: 'deck123', queueType: 'ranked', voice: 'no_voice', voiceFlexible: true, durationMinutes: 30,
    })
    // The click opens the waiting tab / asks for notifications, then the watch starts
    expect(prepareQueueAlerts).toHaveBeenCalled()
    expect(startQueueWatch).toHaveBeenCalledWith(30)
    expect(await screen.findByText(/You're in the/)).toBeInTheDocument()
    leaveQueues.mockResolvedValue(STATUS)
    await userEvent.click(screen.getByRole('button', { name: /Leave queue/ }))
    expect(leaveQueues).toHaveBeenCalled()
    await waitFor(() => expect(stopQueueWatch).toHaveBeenCalledWith({ closeTab: true }))
  })

  it('shows the bot refusal when the join is turned down', async () => {
    mockAuth = { user: DISCORD_USER, loading: false }
    getQueueStatus.mockResolvedValue(STATUS)
    joinQueue.mockRejectedValue(new Error('Play 2 Casual or Unranked games first'))
    await openBox()
    await userEvent.click(await screen.findByRole('button', { name: 'Join Ranked' }))
    expect(await screen.findByText(/Play 2 Casual/)).toBeInTheDocument()
    expect(stopQueueWatch).toHaveBeenCalledWith({ closeTab: true })
    expect(startQueueWatch).not.toHaveBeenCalled()
  })

  it('shows the game link once paired', async () => {
    mockAuth = { user: DISCORD_USER, loading: false }
    getQueueStatus.mockResolvedValue({
      ...STATUS, result: { game_url: 'https://playsorceryonline.com/?m=x', opponent_name: 'Sky' },
    })
    await openBox()
    const link = await screen.findByRole('link', { name: /Open your game/i })
    expect(link).toHaveAttribute('href', 'https://playsorceryonline.com/?m=x')
    expect(screen.getByText(/vs Sky/)).toBeInTheDocument()
  })

  it('points non-members to the Discord invite', async () => {
    mockAuth = { user: DISCORD_USER, loading: false }
    getQueueStatus.mockResolvedValue({ membership: 'not_member', summit_invite_url: 'https://discord.gg/x', queues: [] })
    await openBox()
    expect(await screen.findByRole('link', { name: /Join the Summit Discord/i })).toHaveAttribute('href', 'https://discord.gg/x')
  })

  it('hides Join while a game is still open', async () => {
    mockAuth = { user: DISCORD_USER, loading: false }
    getQueueStatus.mockResolvedValue({ ...STATUS, game_open: true })
    await openBox()
    expect(await screen.findByText(/still have a game open/)).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: /^Join/ })).not.toBeInTheDocument()
  })

  it('treats a join the bot quietly turned down as failed', async () => {
    mockAuth = { user: DISCORD_USER, loading: false }
    getQueueStatus.mockResolvedValue(STATUS)
    joinQueue.mockResolvedValue({ ...STATUS, game_open: true })
    await openBox()
    await userEvent.click(await screen.findByRole('button', { name: 'Join Ranked' }))
    expect(await screen.findByText(/still have a game open/)).toBeInTheDocument()
    expect(startQueueWatch).not.toHaveBeenCalled()
    expect(stopQueueWatch).toHaveBeenCalledWith({ closeTab: true })
  })
})

describe('TryDeckButton on deck builder and PSO decks', () => {
  it('joins with a saved builder deck and shows the page own practice link', async () => {
    mockAuth = { user: DISCORD_USER, loading: false }
    getQueueStatus.mockResolvedValue(STATUS)
    joinQueue.mockResolvedValue({
      ...STATUS,
      queues: STATUS.queues.map((q) => (q.type === 'ranked' ? { ...q, joined: true } : q)),
    })
    render(
      <TryDeckButton
        summitDeckId="uiv_TkBDeGaw"
        avatarName="Sparkmage"
        queueNote="The queue uses the last saved version of this deck."
        practice={<a href="https://playsorceryonline.com/play?decklist=x">Open a practice table ↗</a>}
      />,
    )
    await userEvent.click(screen.getByRole('button', { name: /Try this Deck/i }))
    expect(screen.getByText(/last saved version/)).toBeInTheDocument()
    expect(screen.getByRole('link', { name: /practice table/i })).toHaveAttribute('href', expect.stringContaining('/play?decklist='))
    await userEvent.click(await screen.findByRole('button', { name: 'Join Ranked' }))
    expect(joinQueue).toHaveBeenCalledWith(expect.objectContaining({ summitDeckId: 'uiv_TkBDeGaw', queueType: 'ranked' }))
    expect(createPsoTable).not.toHaveBeenCalled()
  })

  it('joins with a Play Sorcery Online deck', async () => {
    mockAuth = { user: DISCORD_USER, loading: false }
    getQueueStatus.mockResolvedValue(STATUS)
    joinQueue.mockResolvedValue({
      ...STATUS,
      queues: STATUS.queues.map((q) => (q.type === 'ranked' ? { ...q, joined: true } : q)),
    })
    render(<TryDeckButton psoDeckId="pD-1gXa3cg8c" avatarName="Sparkmage" />)
    await userEvent.click(screen.getByRole('button', { name: /Try this Deck/i }))
    // No server practice table for a PSO deck unless the page passes one
    expect(screen.queryByRole('button', { name: /practice table/i })).not.toBeInTheDocument()
    await userEvent.click(await screen.findByRole('button', { name: 'Join Ranked' }))
    expect(joinQueue).toHaveBeenCalledWith(expect.objectContaining({ psoDeckId: 'pD-1gXa3cg8c' }))
  })

  it('asks to save an unsaved builder deck before queueing', async () => {
    mockAuth = { user: DISCORD_USER, loading: false }
    render(<TryDeckButton avatarName="Sparkmage" practice={<span>practice</span>} />)
    await userEvent.click(screen.getByRole('button', { name: /Try this Deck/i }))
    expect(screen.getByText(/Save this deck first/)).toBeInTheDocument()
    expect(getQueueStatus).not.toHaveBeenCalled()
    expect(screen.getByText('practice')).toBeInTheDocument()
  })
})
