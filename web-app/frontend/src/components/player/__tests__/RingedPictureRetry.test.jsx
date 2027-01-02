import { describe, it, expect, vi, afterEach } from 'vitest'
import { render, screen, act } from '@testing-library/react'

vi.mock('@/api/client', () => ({ get: vi.fn() }))

import { get } from '@/api/client'
import RingedPicture, { resetProfileLooks, LOOKS_RETRY_DELAYS_MS } from '@/components/player/RingedPicture'

const LOOKS = { looks: { 7: { picture: 'https://example.test/p.png', elements: ['Fire'] } } }

afterEach(() => {
  vi.useRealTimers()
  resetProfileLooks()
  get.mockReset()
})

describe('RingedPicture looks request', () => {
  it('tries again after a failed request instead of showing initials for good', async () => {
    vi.useFakeTimers()
    resetProfileLooks()
    get.mockRejectedValueOnce(new Error('502 during deploy')).mockResolvedValueOnce(LOOKS)
    render(<RingedPicture playerId="7" name="Petrus" />)
    await act(async () => { await Promise.resolve() })
    expect(screen.getByText('PE')).toBeInTheDocument()
    await act(async () => { await vi.advanceTimersByTimeAsync(LOOKS_RETRY_DELAYS_MS[0]) })
    expect(get).toHaveBeenCalledTimes(2)
    expect(screen.getByTestId('ringed-picture').querySelector('img').getAttribute('src')).toBe('https://example.test/p.png')
  })

  it('does not keep a failure: a later picture asks again', async () => {
    vi.useFakeTimers()
    resetProfileLooks()
    get.mockRejectedValue(new Error('down'))
    const { unmount } = render(<RingedPicture playerId="7" name="Petrus" />)
    await act(async () => { await vi.advanceTimersByTimeAsync(LOOKS_RETRY_DELAYS_MS.reduce((a, b) => a + b, 0)) })
    expect(get).toHaveBeenCalledTimes(LOOKS_RETRY_DELAYS_MS.length + 1)
    unmount()
    get.mockReset()
    get.mockResolvedValue(LOOKS)
    render(<RingedPicture playerId="7" name="Petrus" />)
    await act(async () => { await vi.advanceTimersByTimeAsync(0) })
    expect(get).toHaveBeenCalledTimes(1)
    expect(screen.getByTestId('ringed-picture').querySelector('img')).not.toBeNull()
  })
})
