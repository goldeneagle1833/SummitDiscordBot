import { describe, it, expect, vi } from 'vitest'
import { renderHook, waitFor } from '@testing-library/react'

vi.mock('@/api/client', () => ({ post: vi.fn() }))
import { post } from '@/api/client'
import useViewCount from '../useViewCount'

describe('useViewCount', () => {
  it('counts the visit and returns the page views', async () => {
    post.mockResolvedValue({ views: 7 })
    const { result } = renderHook(() => useViewCount('card', 'Pudge Butcher'))
    expect(result.current).toBeNull()
    await waitFor(() => expect(result.current).toBe(7))
    expect(post).toHaveBeenCalledWith('/api/views/card', { id: 'Pudge Butcher' })
  })

  it('stays empty when the call fails or there is no id', async () => {
    post.mockRejectedValue(new Error('nope'))
    const { result } = renderHook(() => useViewCount('card', 'X'))
    await new Promise((r) => setTimeout(r, 10))
    expect(result.current).toBeNull()
    post.mockClear()
    renderHook(() => useViewCount('card', ''))
    expect(post).not.toHaveBeenCalled()
  })
})
