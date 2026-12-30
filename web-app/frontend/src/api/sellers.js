import { get, post, put, patch, del } from './client'

// Invited sellers (/sell): accept an invite, set up Stripe payouts, earnings
export const getSellerInvite = (token) => get(`/api/store/sell/invite/${encodeURIComponent(token)}`)
export const acceptSellerInvite = (token, storeName) =>
  post(`/api/store/sell/invite/${encodeURIComponent(token)}/accept`, { store_name: storeName })
export const getMySellerStores = () => get('/api/store/sell/mine')
export const startSellerPayoutSetup = (storefrontId, email = '', entityType = 'individual') =>
  post(`/api/store/sell/${storefrontId}/payouts/setup`, { email, entity_type: entityType })
export const refreshSellerPayouts = (storefrontId) => post(`/api/store/sell/${storefrontId}/payouts/refresh`)
export const openSellerStripeDashboard = (storefrontId) => post(`/api/store/sell/${storefrontId}/payouts/dashboard`)

// Store Admin > Sellers (full store admins)
export const adminGetSellers = () => get('/api/store/admin/sellers')
export const adminCreateSellerInvite = (body) => post('/api/store/admin/sellers/invites', body)
export const adminCancelSellerInvite = (id) => del(`/api/store/admin/sellers/invites/${id}`)
export const adminUpdateSellerSettings = (body) => put('/api/store/admin/sellers/settings', body)
export const adminSetSellerPercent = (storefrontId, percent) =>
  patch(`/api/store/admin/sellers/${storefrontId}`, { summit_percent: percent })
export const adminRefreshSeller = (storefrontId) => post(`/api/store/admin/sellers/${storefrontId}/refresh`)
export const adminPaySeller = (storefrontId) => post(`/api/store/admin/sellers/${storefrontId}/pay`)
export const adminReverseSellerSale = (saleId) => post(`/api/store/admin/seller-sales/${saleId}/reverse`)
