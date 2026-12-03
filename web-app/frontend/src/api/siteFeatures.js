import { get, post, put, del } from './client'

// "New feature" announcements (bar under the menu + /new-features page)
export const listFeatures = () => get('/api/features')
export const adminListFeatures = () => get('/api/admin/features')
export const createFeature = (body) => post('/api/admin/features', body)
export const updateFeature = (id, body) => put(`/api/admin/features/${id}`, body)
export const deleteFeature = (id) => del(`/api/admin/features/${id}`)
export const setUpdateHidden = (number, hidden) => put(`/api/admin/features/updates/${number}`, { hidden })
