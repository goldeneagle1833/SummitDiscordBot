// "New feature" bar under the menu (Bruce, 2026-12-03): admins post a short
// note when something new ships, and each person sees the newest one they
// haven't dismissed. Dismissing marks everything up to it as seen. "Seen" is
// one id: saved to the account when logged in, and in this browser always.

export const FEATURES_SEEN_KEY = 'summit-features-seen'

export function loadLocalFeatureSeen() {
  try {
    const n = Number(localStorage.getItem(FEATURES_SEEN_KEY))
    return Number.isFinite(n) && n > 0 ? n : 0
  } catch {
    return 0
  }
}

export function saveLocalFeatureSeen(id) {
  try {
    localStorage.setItem(FEATURES_SEEN_KEY, String(id))
  } catch {}
}

// Features newer than `seenId`, newest first
export function unseenFeatures(features, seenId) {
  return (features || []).filter((f) => f.id > (seenId || 0))
}

// Is this link on our own site (use the router) or outside (open a new tab)?
export function isSiteLink(link) {
  return !!link && link.startsWith('/') && !link.startsWith('//')
}
