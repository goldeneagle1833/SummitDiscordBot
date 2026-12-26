import { describe, it, expect, vi, beforeEach } from 'vitest'
import { screen } from '@testing-library/react'
import { renderWithRouter } from '@/test/test-utils'

vi.mock('@/api/admin', () => ({ getDeploys: vi.fn() }))
import { getDeploys } from '@/api/admin'
import Deploys from '../Deploys'

const stats = (requests, errors, p95) => ({ requests, errors, p95 })
const RUNNING = {
  available: true, release: 'v1.20261228', now: 1000,
  rollout: {
    kind: 'canary', tag: 'v1.20261228.2', from: 'v1.20261228', state: 'running', reason: '',
    started: 100, updated: 990, plan: '5 20 50', minutes: 10, percent: 20,
    steps: [{ percent: 5, since: 100, ended: 700, verdict: 'passed', new: stats(40, 0, 0.2), live: stats(800, 1, 0.3) }],
    current: { percent: 20, since: 700, new: stats(100, 2, 0.4), live: stats(400, 0, 0.3) },
  },
  history: [
    { kind: 'web', tag: 'v1.20261227', from: 'v1.20261226', state: 'failed', reason: 'health check failed', started: 10, updated: 70 },
  ],
}

describe('Deploys', () => {
  beforeEach(() => { getDeploys.mockReset() })

  it('shows the rollout step, new vs live, and history', async () => {
    getDeploys.mockResolvedValue(RUNNING)
    renderWithRouter(<Deploys />)
    expect(await screen.findByText('v1.20261228.2')).toBeInTheDocument()
    expect(screen.getByText('Rolling out')).toBeInTheDocument()
    expect(screen.getByText(/20% of visitors \(and all admins\)/)).toBeInTheDocument()
    expect(screen.getByText('2 (2.0%)')).toBeInTheDocument()
    expect(screen.getByText('health check failed')).toBeInTheDocument()
  })

  it('says when nothing has been deployed yet', async () => {
    getDeploys.mockResolvedValue({ available: true, release: 'v1.20261225.4', rollout: null, history: [], now: 1 })
    renderWithRouter(<Deploys />)
    expect(await screen.findByText(/No deploys yet/)).toBeInTheDocument()
  })

  it('explains itself before the cutover', async () => {
    getDeploys.mockResolvedValue({ available: false, release: null, rollout: null, history: [], now: 1 })
    renderWithRouter(<Deploys />)
    expect(await screen.findByText(/after the one-time cutover/)).toBeInTheDocument()
  })
})
