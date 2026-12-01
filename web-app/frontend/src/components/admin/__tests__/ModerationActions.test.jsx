import { describe, it, expect, vi, beforeEach } from 'vitest'
import { screen, render, userEvent } from '@/test/test-utils'

vi.mock('@/api/client', async () => {
  const actual = await vi.importActual('@/api/client')
  return { ...actual, post: vi.fn() }
})

import { post } from '@/api/client'
import ModerationActions from '../ModerationActions'

const PROPS = {
  userId: '222222222222222222',
  userName: 'Opponent',
  canModerate: true,
  moderation: null,
  sourceKind: 'report',
  sourceRef: 5,
  playerReason: 'Reported after a match: Rude',
}

describe('ModerationActions', () => {
  beforeEach(() => { post.mockReset() })

  it('asks for confirmation before timing out, then shows the result', async () => {
    post.mockResolvedValue({
      success: true,
      dm_sent: true,
      moderation: { action: 'timeout', duration_minutes: 10080, by_name: 'Bruce', via: 'web', created_at: '2026-10-31 20:00:00' },
    })
    const user = userEvent.setup()
    render(<ModerationActions {...PROPS} />)

    await user.click(screen.getByRole('button', { name: 'Mute' }))
    expect(post).not.toHaveBeenCalled()
    expect(screen.getByRole('dialog')).toHaveTextContent('Mute Opponent?')

    await user.selectOptions(screen.getByRole('combobox'), '10080')
    await user.click(screen.getByRole('button', { name: 'Confirm mute' }))

    expect(post).toHaveBeenCalledWith('/api/admin/moderation', expect.objectContaining({
      action: 'timeout', user_id: PROPS.userId, minutes: 10080, confirm: true,
      reason: 'Reported after a match: Rude', source_kind: 'report', source_ref: 5,
    }))
    expect(await screen.findByText(/Muted 1 week by Bruce/)).toBeInTheDocument()
    expect(screen.getByText('They were DMed the reason.')).toBeInTheDocument()
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument()
  })

  it('ban asks for a reason the player will see, and needs one', async () => {
    post.mockResolvedValue({ success: true, dm_sent: false, moderation: { action: 'ban', by_name: 'Bruce', via: 'web', created_at: '2026-10-31 20:00:00' } })
    const user = userEvent.setup()
    render(<ModerationActions {...PROPS} />)
    await user.click(screen.getByRole('button', { name: 'Ban' }))
    expect(screen.getByText(/sent to the player/)).toBeInTheDocument()
    const box = screen.getByRole('textbox')
    await user.clear(box)
    expect(screen.getByRole('button', { name: 'Confirm ban' })).toBeDisabled()
    await user.type(box, 'Cheating in ranked')
    await user.click(screen.getByRole('button', { name: 'Confirm ban' }))
    expect(post).toHaveBeenCalledWith('/api/admin/moderation', expect.objectContaining({
      action: 'ban', reason: 'Cheating in ranked', confirm: true,
    }))
    expect(await screen.findByText(/Couldn't DM them/)).toBeInTheDocument()
  })

  it('cancel does nothing', async () => {
    const user = userEvent.setup()
    render(<ModerationActions {...PROPS} />)
    await user.click(screen.getByRole('button', { name: 'Ban' }))
    await user.click(screen.getByRole('button', { name: 'Cancel' }))
    expect(post).not.toHaveBeenCalled()
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument()
  })

  it('keeps the dialog open and shows Discord errors', async () => {
    post.mockRejectedValue(new Error('Discord refused. The bot needs Ban Members'))
    const user = userEvent.setup()
    render(<ModerationActions {...PROPS} />)
    await user.click(screen.getByRole('button', { name: 'Ban' }))
    await user.click(screen.getByRole('button', { name: 'Confirm ban' }))
    expect(await screen.findByText(/Ban Members/)).toBeInTheDocument()
    expect(screen.getByRole('dialog')).toBeInTheDocument()
  })

  it('has no buttons for accounts without Discord', () => {
    render(<ModerationActions {...PROPS} userId="google_1" canModerate={false} />)
    expect(screen.queryByRole('button')).not.toBeInTheDocument()
    expect(screen.getByText('No Discord account')).toBeInTheDocument()
  })
})

describe('ModerationActions pairing block', () => {
  beforeEach(() => { post.mockReset() })

  it('sends the duration and a reason the player will see', async () => {
    post.mockResolvedValue({ success: true, moderation: { action: 'pairing_block', duration_label: '72 hours', by_name: 'Bruce', via: 'web', created_at: '2026-10-31 20:00:00' } })
    const user = userEvent.setup()
    render(<ModerationActions {...PROPS} playerReason="Reported after a match: Rude" />)
    await user.click(screen.getByRole('button', { name: 'Timeout' }))
    expect(screen.getByRole('dialog')).toHaveTextContent('sent to the player')
    expect(screen.getByRole('textbox')).toHaveValue('Reported after a match: Rude')
    await user.selectOptions(screen.getByRole('combobox'), '72h')
    await user.click(screen.getByRole('button', { name: 'Confirm timeout' }))
    expect(post).toHaveBeenCalledWith('/api/admin/moderation', expect.objectContaining({
      action: 'pairing_block', duration: '72h', reason: 'Reported after a match: Rude', confirm: true,
    }))
    expect(await screen.findByText(/Timed out 72 hours by Bruce/)).toBeInTheDocument()
  })

  it('needs a reason', async () => {
    const user = userEvent.setup()
    render(<ModerationActions {...PROPS} playerReason="" />)
    await user.click(screen.getByRole('button', { name: 'Timeout' }))
    expect(screen.getByRole('button', { name: 'Confirm timeout' })).toBeDisabled()
  })

  it('offers 1 week', async () => {
    post.mockResolvedValue({ success: true, moderation: { action: 'pairing_block', duration_label: '1 week', by_name: 'Bruce', via: 'web', created_at: '2026-11-29 20:00:00' } })
    const user = userEvent.setup()
    render(<ModerationActions {...PROPS} playerReason="Rude" />)
    await user.click(screen.getByRole('button', { name: 'Timeout' }))
    await user.selectOptions(screen.getByRole('combobox'), '1w')
    await user.click(screen.getByRole('button', { name: 'Confirm timeout' }))
    expect(post).toHaveBeenCalledWith('/api/admin/moderation', expect.objectContaining({
      action: 'pairing_block', duration: '1w', custom_hours: undefined,
    }))
  })

  it('sends a custom length in hours', async () => {
    post.mockResolvedValue({ success: true, moderation: { action: 'pairing_block', duration_label: '10 days', by_name: 'Bruce', via: 'web', created_at: '2026-11-29 20:00:00' } })
    const user = userEvent.setup()
    render(<ModerationActions {...PROPS} playerReason="Rude" />)
    await user.click(screen.getByRole('button', { name: 'Timeout' }))
    await user.selectOptions(screen.getByRole('combobox'), 'custom')
    const confirmBtn = screen.getByRole('button', { name: 'Confirm timeout' })
    expect(confirmBtn).toBeDisabled()
    await user.type(screen.getByLabelText('Custom length amount'), '10')
    expect(confirmBtn).toBeEnabled()
    await user.click(confirmBtn)
    expect(post).toHaveBeenCalledWith('/api/admin/moderation', expect.objectContaining({
      action: 'pairing_block', duration: 'custom', custom_hours: 240,
    }))
    expect(await screen.findByText(/Timed out 10 days by Bruce/)).toBeInTheDocument()
  })

  it('blocks a custom length over 365 days', async () => {
    const user = userEvent.setup()
    render(<ModerationActions {...PROPS} playerReason="Rude" />)
    await user.click(screen.getByRole('button', { name: 'Timeout' }))
    await user.selectOptions(screen.getByRole('combobox'), 'custom')
    await user.selectOptions(screen.getByLabelText('Custom length unit'), '168')
    await user.type(screen.getByLabelText('Custom length amount'), '60')
    expect(screen.getByText('Pick 1 hour up to 365 days.')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Confirm timeout' })).toBeDisabled()
  })

  it('shadow ban is silent: reason starts empty, says the player is not told', async () => {
    post.mockResolvedValue({
      success: true, dm_sent: null,
      moderation: { action: 'shadow_ban', by_name: 'Bruce', via: 'web', created_at: '2026-12-01 16:00:00' },
      status: { shadow_ban: { banned_at: '2026-12-01T16:00:00+00:00', by_name: 'Bruce' } },
    })
    const user = userEvent.setup()
    render(<ModerationActions {...PROPS} />)
    await user.click(screen.getByRole('button', { name: 'Shadow ban' }))
    const dialog = screen.getByRole('dialog')
    expect(dialog).toHaveTextContent('Shadow ban Opponent?')
    expect(dialog).toHaveTextContent(/never paired/)
    expect(screen.getByText(/only mods see this/)).toBeInTheDocument()
    expect(screen.queryByRole('combobox')).not.toBeInTheDocument()
    const box = screen.getByRole('textbox')
    expect(box).toHaveValue('')
    expect(screen.getByRole('button', { name: 'Confirm shadow ban' })).toBeDisabled()
    await user.type(box, 'Win trading')
    await user.click(screen.getByRole('button', { name: 'Confirm shadow ban' }))
    expect(post).toHaveBeenCalledWith('/api/admin/moderation', expect.objectContaining({
      action: 'shadow_ban', reason: 'Win trading', confirm: true,
    }))
    expect(await screen.findByText(/Shadow banned by Bruce/)).toBeInTheDocument()
    expect(screen.getByText('Silent: the player was not told.')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Lift shadow ban' })).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Shadow ban' })).not.toBeInTheDocument()
  })
})
