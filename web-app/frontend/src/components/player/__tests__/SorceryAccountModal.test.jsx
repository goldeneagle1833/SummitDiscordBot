import { describe, it, expect, vi, beforeEach } from 'vitest'
import { render, screen, fireEvent, waitFor } from '@testing-library/react'
import { MemoryRouter } from 'react-router-dom'

vi.mock('@/api/paperFinishes', () => ({
  getMySorceryAccount: vi.fn(),
  getEventLinkStatus: vi.fn(),
  linkSorceryName: vi.fn(),
  previewSorceryName: vi.fn(),
  unlinkSorceryName: vi.fn(),
}))

import * as api from '@/api/paperFinishes'
import SorceryAccountModal from '../SorceryAccountModal'

const open = (props = {}) =>
  render(<MemoryRouter><SorceryAccountModal onClose={() => {}} {...props} /></MemoryRouter>)

describe('SorceryAccountModal', () => {
  beforeEach(() => {
    vi.resetAllMocks()
    api.getMySorceryAccount.mockResolvedValue({ links: [], max_names: 3 })
    api.previewSorceryName.mockResolvedValue({ events: [] })
  })

  it('links a typed name and reports what it found', async () => {
    const onChanged = vi.fn()
    api.linkSorceryName.mockResolvedValue({ sorcery_name: 'PeterTheGreat', events: [{ folder: 'a' }, { folder: 'b' }] })
    open({ onChanged })
    fireEvent.change(await screen.findByLabelText('Sorcery TCG name'), { target: { value: 'PeterTheGreat' } })
    fireEvent.click(screen.getByRole('button', { name: 'Link' }))
    expect(await screen.findByText(/2 events added to your profile/)).toBeTruthy()
    expect(api.linkSorceryName).toHaveBeenCalledWith('PeterTheGreat')
    expect(onChanged).toHaveBeenCalled()
  })

  it('explains a name someone else has, with a feedback link', async () => {
    api.linkSorceryName.mockRejectedValue(new Error('"Aria" is already linked to another Summit player. If it is your account, send us feedback and a moderator will sort it out.'))
    open()
    fireEvent.change(await screen.findByLabelText('Sorcery TCG name'), { target: { value: 'Aria' } })
    fireEvent.click(screen.getByRole('button', { name: 'Link' }))
    expect(await screen.findByRole('link', { name: 'Send feedback' })).toBeTruthy()
  })

  it('lists an event\'s players to pick from, with taken names disabled', async () => {
    api.getEventLinkStatus.mockResolvedValue({
      available: true,
      you: null,
      names: [
        { place: 1, label: 'Winner', display_name: 'Aria', name: 'aria_s', avatar: 'Druid', taken: true, yours: false },
        { place: 3, label: null, display_name: 'Peter The Great', name: 'PeterTheGreat', avatar: 'Sparkmage', taken: false, yours: false },
      ],
    })
    api.linkSorceryName.mockResolvedValue({ sorcery_name: 'PeterTheGreat', events: [{ folder: 'x' }] })
    open({ eventFolder: 'LinCon 2026' })
    expect(await screen.findByText('Which one is you?')).toBeTruthy()
    expect(screen.getByRole('button', { name: /Aria/ }).disabled).toBe(true)
    fireEvent.click(screen.getByRole('button', { name: /Peter The Great/ }))
    await waitFor(() => expect(api.linkSorceryName).toHaveBeenCalledWith('PeterTheGreat'))
  })

  it('stops offering new names at the limit', async () => {
    api.getMySorceryAccount.mockResolvedValue({
      links: [1, 2, 3].map((i) => ({ name_key: `n${i}`, sorcery_name: `Name ${i}`, events: i })),
      max_names: 3,
    })
    open()
    expect(await screen.findByText(/the most allowed/)).toBeTruthy()
    expect(screen.queryByLabelText('Sorcery TCG name')).toBeNull()
  })
})
