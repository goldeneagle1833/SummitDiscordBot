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

  it('sends a typed name for admin approval', async () => {
    const onChanged = vi.fn()
    api.linkSorceryName.mockResolvedValue({ sorcery_name: 'PeterTheGreat', status: 'pending', conflict: false, events: [{ folder: 'a' }] })
    open({ onChanged })
    fireEvent.change(await screen.findByLabelText('Sorcery TCG name'), { target: { value: 'PeterTheGreat' } })
    fireEvent.click(screen.getByRole('button', { name: 'Link' }))
    expect(await screen.findByText(/Sent "PeterTheGreat" to an admin for approval/)).toBeTruthy()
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
      links: ['approved', 'pending', 'pending'].map((status, i) => ({ name_key: `n${i}`, sorcery_name: `Name ${i}`, status, events: i })),
      max_names: 3,
    })
    open()
    expect(await screen.findByText(/the most allowed/)).toBeTruthy()
    expect(screen.queryByLabelText('Sorcery TCG name')).toBeNull()
  })

  it('shows waiting, approved and turned-down names, and warns about a taken name', async () => {
    api.getMySorceryAccount.mockResolvedValue({
      links: [
        { name_key: 'a', sorcery_name: 'Alpha', status: 'approved', events: 2 },
        { name_key: 'b', sorcery_name: 'Beta', status: 'pending', events: 1 },
        { name_key: 'c', sorcery_name: 'Gamma', status: 'rejected', note: 'Not you', events: 0 },
      ],
      max_names: 3,
    })
    api.linkSorceryName.mockResolvedValue({ sorcery_name: 'Delta', status: 'pending', conflict: true, events: [] })
    open()
    expect(await screen.findByText(/Linked · 2 events/)).toBeTruthy()
    expect(screen.getByText(/Waiting for admin approval/)).toBeTruthy()
    expect(screen.getByText('Not approved: Not you')).toBeTruthy()
    expect(screen.getByRole('button', { name: 'Withdraw' })).toBeTruthy()
    fireEvent.change(screen.getByLabelText('Sorcery TCG name'), { target: { value: 'Delta' } })
    fireEvent.click(screen.getByRole('button', { name: 'Link' }))
    expect(await screen.findByText(/already tied to another Summit profile/)).toBeTruthy()
  })
})
