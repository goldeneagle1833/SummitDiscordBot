import { describe, it, expect, vi } from 'vitest'
import { render, screen, fireEvent } from '@testing-library/react'
import { MemoryRouter } from 'react-router-dom'
import { IdentityAvatarPicker, timeLeft } from '../GuildBits'

describe('IdentityAvatarPicker', () => {
  it('greys out Avatars other members already picked', () => {
    const onChange = vi.fn()
    render(<IdentityAvatarPicker avatars={['Druid', 'Sparkmage']} taken={['Druid']} value="" onChange={onChange} />)
    expect(screen.getByRole('option', { name: 'Druid (taken)' }).disabled).toBe(true)
    fireEvent.change(screen.getByRole('combobox'), { target: { value: 'Sparkmage' } })
    expect(onChange).toHaveBeenCalledWith('Sparkmage')
  })
})

describe('timeLeft', () => {
  it('counts down to the end', () => {
    const inThreeDays = new Date(Date.now() + 3 * 86400000).toISOString().slice(0, 19).replace('T', ' ')
    expect(timeLeft(inThreeDays)).toBe('in 3 days')
    expect(timeLeft('2000-01-01 00:00:00')).toBe('now')
  })
})

describe('guildBackdrop', () => {
  it('puts the banner (else the emblem) under a dark wash', async () => {
    const { guildBackdrop } = await import('../GuildBits')
    expect(guildBackdrop(null)).toBeNull()
    expect(guildBackdrop({ tag: 'X' })).toBeNull()
    const row = guildBackdrop({ banner_url: '/static/uploads/guilds/b.webp', emblem_url: '/e.webp' }, 'row')
    expect(row.backgroundImage).toContain('linear-gradient(90deg')
    expect(row.backgroundImage).toContain('url("/static/uploads/guilds/b.webp")')
    const head = guildBackdrop({ emblem_url: '/e.webp' }, 'header')
    expect(head.backgroundImage).toContain('linear-gradient(180deg')
    expect(head.backgroundImage).toContain('url("/e.webp")')
  })
})
