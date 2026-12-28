import { get, post, put, del } from './client'

// Public (logged-in applicant)
export const submitApplication = (payload) =>
  post('/api/explorer/applications', payload)

export const getMyApplication = () => get('/api/explorer/applications/mine')

// With an id, edits that application; without one, their newest.
export const updateMyApplication = (id, payload) =>
  id == null
    ? put('/api/explorer/applications/mine', payload)
    : put(`/api/explorer/applications/mine/${id}`, payload)

// Explorer admin review
export const getApplications = (status) =>
  get(`/api/explorer/applications${status ? `?status=${encodeURIComponent(status)}` : ''}`)

export const getApplication = (id) => get(`/api/explorer/applications/${id}`)

export const voteOnApplication = (id, scores) =>
  post(`/api/explorer/applications/${id}/vote`, scores)

export const setApplicationStatus = (id, status) =>
  post(`/api/explorer/applications/${id}/status`, { status })

export const getPublishPreview = () => get('/api/explorer/applications/publish')

export const publishDecisions = (confirm) =>
  post('/api/explorer/applications/publish', { confirm })

export const addApplicationComment = (id, body) =>
  post(`/api/explorer/applications/${id}/comments`, { body })

export const addCandidate = (payload) =>
  post('/api/explorer/applications/candidates', payload)

export const deleteApplication = (id) => del(`/api/explorer/applications/${id}`)

export const regeocodeApplication = (id) =>
  post(`/api/explorer/applications/${id}/geocode`)

export const refreshLgsAttendance = (id) =>
  post(`/api/explorer/applications/${id}/lgs-attendance`)

export const EXPORT_CSV_URL = '/api/explorer/applications/export.csv'

export const confirmApplicationDates = (id) =>
  post(`/api/explorer/applications/${id}/dates/confirm`)

// dates: [{ start, end }] (ISO), up to three.
export const setApplicationDates = (id, dates) =>
  put(`/api/explorer/applications/${id}/dates`, { dates })

// The approved/rejected messages Publish sends by Discord DM and email.
export const getDecisionMessages = () => get('/api/explorer/applications/messages')

export const saveDecisionMessages = (messages) =>
  put('/api/explorer/applications/messages', messages)

// Approved Navigators share their sorcerytcg.com event page + date.
// A blank event_url clears it.
export const setMyEventLink = (id, eventUrl, eventDate) =>
  put(`/api/explorer/applications/mine/${id}/event`, { event_url: eventUrl, event_date: eventDate })

export const setEventLink = (id, eventUrl, eventDate) =>
  put(`/api/explorer/applications/${id}/event`, { event_url: eventUrl, event_date: eventDate })

// Public: approved events with links, for the map and calendar.
export const getUpcomingEvents = () => get('/api/explorer/applications/upcoming-events')

// Message a group of applicants (DM, email, site notification).
export const getBroadcastGroups = () => get('/api/explorer/applications/broadcast')

export const sendBroadcast = (payload) => post('/api/explorer/applications/broadcast', payload)

// Whether the Host page takes new applications (public), and the admin switch.
export const getApplicationsOpen = () => get('/api/explorer/applications/open')

export const setApplicationsOpen = (open) => post('/api/explorer/applications/open', { open })

// Explorer admins only. Blank clears it.
export const setConfirmedDate = (id, confirmedDate) =>
  put(`/api/explorer/applications/${id}/confirmed-date`, { confirmed_date: confirmedDate || '' })

// { latitude, longitude, label } for a ZIP code or "City, State" (bundled ZIP list, no outside calls)
export const locatePlace = (q) => get(`/api/explorer/applications/locate?q=${encodeURIComponent(q)}`)

// Navigator event fee ($10 per player). sessionId: back from Stripe Checkout.
export const getMyFee = (id, sessionId) =>
  get(`/api/explorer/applications/mine/${id}/fee${sessionId ? `?session_id=${encodeURIComponent(sessionId)}` : ''}`)

export const payMyFee = (id) => post(`/api/explorer/applications/mine/${id}/fee/checkout`)

// Explorer admins: every fee due or paid, confirm, and who checks Stripe.
export const getFees = () => get('/api/explorer/applications/fees')

export const confirmFee = (id, note) =>
  post(`/api/explorer/applications/fees/${id}/confirm`, { note })

export const undoConfirmFee = (id) =>
  post(`/api/explorer/applications/fees/${id}/confirm`, { undo: true })

export const setFeeCheckers = (checkers) =>
  put('/api/explorer/applications/fees/checkers', { checkers })
