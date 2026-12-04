import { describe, it, expect, vi } from 'vitest'
import { screen, waitFor, fireEvent } from '@testing-library/react'
import { renderWithRouter } from '@/test/test-utils'
import QueueVoiceChoicesSection from '../QueueVoiceChoicesSection'
import { get } from '@/api/client'

vi.mock('@/api/client', () => ({ get: vi.fn() }))

const body = {
  days: 30,
  logging_since: '2026-12-03T15:00:00-05:00',
  joins: 4, players: 3, voice: 3, no_voice: 3, voice_only: 1, no_voice_only: 1, both: 2,
  queues: [
    { queue_type: 'ranked', label: 'Ranked', joins: 3, players: 3, voice: 2, no_voice: 2, voice_only: 1, no_voice_only: 1, both: 1 },
    { queue_type: 'testing', label: 'Casual', joins: 1, players: 1, voice: 1, no_voice: 1, voice_only: 0, no_voice_only: 0, both: 1 },
  ],
}

describe('QueueVoiceChoicesSection', () => {
  it('shows both option totals and each queue', async () => {
    get.mockResolvedValue(body)
    renderWithRouter(<QueueVoiceChoicesSection />)
    await waitFor(() => expect(screen.getByText('🔊 Voice picked')).toBeInTheDocument())
    expect(screen.getByText('🔇 No voice picked')).toBeInTheDocument()
    expect(screen.getByText('Both boxes')).toBeInTheDocument()
    expect(screen.getByText('Ranked')).toBeInTheDocument()
    expect(screen.getByText('Casual')).toBeInTheDocument()
    expect(screen.getAllByText('75% of joins')).toHaveLength(2)
  })

  it('changes the time range', async () => {
    get.mockResolvedValue(body)
    renderWithRouter(<QueueVoiceChoicesSection />)
    await waitFor(() => expect(get).toHaveBeenCalledWith('/api/admin/queue-voice-choices?days=30'))
    fireEvent.click(screen.getByRole('button', { name: 'All time' }))
    await waitFor(() => expect(get).toHaveBeenCalledWith('/api/admin/queue-voice-choices?days=0'))
  })

  it('says when nobody joined', async () => {
    get.mockResolvedValue({ ...body, joins: 0, queues: [] })
    renderWithRouter(<QueueVoiceChoicesSection />)
    await waitFor(() => expect(screen.getByText('No queue joins in this range yet.')).toBeInTheDocument())
  })
})
