import { describe, it, expect, vi } from 'vitest'
import { render, screen, fireEvent } from '@testing-library/react'
import { MemoryRouter } from 'react-router-dom'
import { IdentityAvatarPicker, WarRow, timeLeft } from '../GuildBits'

describe('IdentityAvatarPicker', () => {
  it('greys out Avatars other members already picked', () => {
    const onChange = vi.fn()
    render(<IdentityAvatarPicker avatars={['Druid', 'Sparkmage']} taken={['Druid']} value="" onChange={onChange} />)
    expect(screen.getByRole('option', { name: 'Druid (taken)' }).disabled).toBe(true)
    fireEvent.change(screen.getByRole('combobox'), { target: { value: 'Sparkmage' } })
    expect(onChange).toHaveBeenCalledWith('Sparkmage')
  })
})

describe('WarRow', () => {
  it('shows both guilds and the score', () => {
    const war = {
      id: 1, status: 'finished', ends_at: '2026-01-01 00:00:00',
      challenger: { id: 1, name: 'Frogs', tag: 'FROG', wins: 5 },
      defender: { id: 2, name: 'Toads', tag: 'TOAD', wins: 3 },
    }
    render(<MemoryRouter><ul><WarRow war={war} /></ul></MemoryRouter>)
    expect(screen.getByText('Frogs')).toBeTruthy()
    expect(screen.getByText('Toads')).toBeTruthy()
    expect(screen.getByText('5')).toBeTruthy()
    expect(screen.getByText('final')).toBeTruthy()
  })

  it('counts down to the end', () => {
    const inThreeDays = new Date(Date.now() + 3 * 86400000).toISOString().slice(0, 19).replace('T', ' ')
    expect(timeLeft(inThreeDays)).toBe('in 3 days')
    expect(timeLeft('2000-01-01 00:00:00')).toBe('now')
  })
})

describe('HpBar', () => {
  it('shows the hit points left', async () => {
    const { HpBar } = await import('../BountyBoss')
    render(<HpBar hp={2000} left={500} />)
    const meter = screen.getByRole('meter')
    expect(meter.getAttribute('aria-valuenow')).toBe('500')
    expect(meter.firstChild.style.width).toBe('25%')
  })
})
