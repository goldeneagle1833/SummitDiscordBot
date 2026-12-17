import { get, post, put, patch } from './client'

// Booking modal: a coaching listing's options and the approved coaches
export const getCoachingListing = (productId) => get(`/api/store/coaching/${productId}`)

// Coaches: their own sessions, earnings and Stripe payout setup
export const getMyCoaching = () => get('/api/coaching/me')
export const startCoachPayoutSetup = () => post('/api/coaching/me/payouts/onboard')
export const refreshCoachPayouts = () => post('/api/coaching/me/payouts/refresh')
export const openCoachStripeDashboard = () => post('/api/coaching/me/payouts/dashboard')
export const markCoachingSessionDone = (sessionId) => post(`/api/coaching/sessions/${sessionId}/done`)

// Store Admin > Coaching
export const adminGetCoaching = () => get('/api/store/admin/coaching')
export const adminCreateCoachingOption = (data) => post('/api/store/admin/coaching/options', data)
export const adminUpdateCoachingOption = (id, data) => patch(`/api/store/admin/coaching/options/${id}`, data)
export const adminAddCoach = (data) => post('/api/store/admin/coaching/coaches', data)
export const adminUpdateCoach = (id, data) => patch(`/api/store/admin/coaching/coaches/${id}`, data)
export const adminPayCoach = (id, note = '') => post(`/api/store/admin/coaching/coaches/${id}/pay`, { note })
export const adminRefreshCoach = (id) => post(`/api/store/admin/coaching/coaches/${id}/refresh`)
// action: done | reopen | reverse | reversal-handled
export const adminCoachingSessionAction = (id, action) =>
  post(`/api/store/admin/coaching/sessions/${id}/${action}`)
export const adminSetCoachingSettings = (data) => put('/api/store/admin/coaching/settings', data)
export const coachPayoutsCsvUrl = (year) =>
  `/api/store/admin/coaching/payouts.csv${year ? `?year=${year}` : ''}`
