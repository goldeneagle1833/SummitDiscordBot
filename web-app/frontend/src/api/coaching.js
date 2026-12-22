import { get, post, put, patch, del } from './client'

// Booking modal: a coaching listing's options and the approved coaches
export const getCoachingListing = (productId) => get(`/api/store/coaching/${productId}`)
// Profile marker: { coach: {id, display_name} | null, product_id }
export const getCoachCard = (userId) => get(`/api/coaching/coach-card/${encodeURIComponent(userId)}`)
// Store link: the Coaching tab with this coach picked
export const bookCoachHref = (coachId) => `/store?storefront=coaching&coach=${coachId}`

// Coaches: their own sessions, earnings and Stripe payout setup
export const getMyCoaching = () => get('/api/coaching/me')
export const startCoachPayoutSetup = (email = '') => post('/api/coaching/me/payouts/onboard', { email })
export const refreshCoachPayouts = () => post('/api/coaching/me/payouts/refresh')
export const openCoachStripeDashboard = () => post('/api/coaching/me/payouts/dashboard')
export const markCoachingSessionDone = (sessionId, deliveryUrl = '') =>
  post(`/api/coaching/sessions/${sessionId}/done`, deliveryUrl ? { delivery_url: deliveryUrl } : {})
// Coach's availability, time zone, tags, booking limit, pause
export const updateMyCoachProfile = (data) => patch('/api/coaching/me/profile', data)
// Buyer rates a done session 1-5 (comment optional)
export const rateCoachingSession = (sessionId, rating, comment) =>
  post(`/api/coaching/sessions/${sessionId}/rate`, comment === undefined ? { rating } : { rating, comment })

// Store Admin > Coaching
export const adminGetCoaching = () => get('/api/store/admin/coaching')
// Stats card: bookings, buyers, ratings, turnaround, page views. days: 30 | 90 | 365 | 0 (all time)
export const adminGetCoachingStats = (days = 30) => get(`/api/store/admin/coaching/stats?days=${days}`)
// One click: make the hidden listing the store's Coaching tab books against
export const adminSetupCoaching = () => post('/api/store/admin/coaching/setup')
export const adminSetCoachingLive = (live) => post('/api/store/admin/coaching/live', { live })
export const adminCreateCoachingOption = (data) => post('/api/store/admin/coaching/options', data)
export const adminUpdateCoachingOption = (id, data) => patch(`/api/store/admin/coaching/options/${id}`, data)
export const adminAddCoach = (data) => post('/api/store/admin/coaching/coaches', data)
export const adminUpdateCoach = (id, data) => patch(`/api/store/admin/coaching/coaches/${id}`, data)
// Delete a past coach's account (409 + reason if they have open sessions or money owed)
export const adminDeleteCoach = (id) => del(`/api/store/admin/coaching/coaches/${id}`)
export const adminPayCoach = (id, note = '') => post(`/api/store/admin/coaching/coaches/${id}/pay`, { note })
export const adminRefreshCoach = (id) => post(`/api/store/admin/coaching/coaches/${id}/refresh`)
// action: done | reopen | reverse | reversal-handled
export const adminCoachingSessionAction = (id, action) =>
  post(`/api/store/admin/coaching/sessions/${id}/${action}`)
export const adminSetCoachingSettings = (data) => put('/api/store/admin/coaching/settings', data)
// PSO's cut: private setup link, Stripe check, pay (or record paid outside Stripe)
export const adminPartnerSetupLink = (fresh = false) =>
  post('/api/store/admin/coaching/partner/setup-link', { new: fresh })
export const adminRefreshPartner = () => post('/api/store/admin/coaching/partner/refresh')
export const adminPayPartner = (outside = false, note = '') =>
  post('/api/store/admin/coaching/partner/pay', { outside, note })
// PSO's setup page (no login, key from the link)
export const startPartnerSetup = (key, email = '') => post('/api/coaching/partner-setup', { key, email })
export const checkPartnerSetup = (key) => post('/api/coaching/partner-setup', { key, check: true })
export const coachPayoutsCsvUrl = (year) =>
  `/api/store/admin/coaching/payouts.csv${year ? `?year=${year}` : ''}`
// Coaches' own services (shown only under that coach in the booking window)
export const addMyCoachService = (data) => post('/api/coaching/me/services', data)
export const updateMyCoachService = (id, data) => patch(`/api/coaching/me/services/${id}`, data)
// Applying to coach (/coaching for players who aren't coaches)
export const getMyCoachApplication = () => get('/api/coaching/application')
export const submitCoachApplication = (data) => post('/api/coaching/application', data)
export const withdrawCoachApplication = () => del('/api/coaching/application')
// Store Admin > Coaching > Coach applications
export const adminGetCoachApplications = () => get('/api/store/admin/coaching/applications')
export const adminReviewCoachApplication = (id, action, data = {}) =>
  post(`/api/store/admin/coaching/applications/${id}/${action}`, data)
