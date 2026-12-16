import { del, get, post, put } from './client'

// Meta Report: see routes/api/meta_reports.py
export const listMetaReports = () => get('/api/meta-reports')
export const getMetaReport = (slug) => get(`/api/meta-reports/${encodeURIComponent(slug)}`)
export const getMetaMapHistory = (slug, view) =>
  get(`/api/meta-reports/${encodeURIComponent(slug)}/map-history${['top', 'even'].includes(view) ? `?view=${view}` : ''}`)
export const getLimitedStats = (range = 'all', format = '') => {
  const q = new URLSearchParams({ range })
  if (format) q.set('format', format)
  return get(`/api/meta-reports/limited?${q}`)
}
export const subscribeMetaReport = (email) => post('/api/meta-reports/subscribe', { email })
export const getMetaReportDm = () => get('/api/meta-reports/dm')
export const setMetaReportDm = (on) => put('/api/meta-reports/dm', { on })
export const confirmMetaReportEmail = (token) => post('/api/meta-reports/email/confirm', { token })
export const unsubscribeMetaReportEmail = (token) => post('/api/meta-reports/email/unsubscribe', { token })

export const adminListMetaReports = () => get('/api/meta-reports/admin')
export const adminGetMetaReport = (slug) => get(`/api/meta-reports/admin/${encodeURIComponent(slug)}`)
export const adminBuildMetaReport = (period) => post('/api/meta-reports/admin/build', { period })
export const adminSaveMetaReportNotes = (slug, counters) =>
  put(`/api/meta-reports/admin/${encodeURIComponent(slug)}/notes`, { counters })
export const adminSaveMetaReportStory = (slug, story) =>
  put(`/api/meta-reports/admin/${encodeURIComponent(slug)}/story`, { story })
export const adminPublishMetaReport = (slug, announce) =>
  post(`/api/meta-reports/admin/${encodeURIComponent(slug)}/publish`, { announce })
export const adminUnpublishMetaReport = (slug) =>
  post(`/api/meta-reports/admin/${encodeURIComponent(slug)}/unpublish`)
export const adminDeleteMetaReport = (slug) => del(`/api/meta-reports/admin/${encodeURIComponent(slug)}`)
