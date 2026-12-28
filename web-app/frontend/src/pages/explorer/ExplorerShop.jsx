import { lazy, useEffect, useState } from 'react'
import { Navigate } from 'react-router-dom'
import Spinner from '@/components/ui/Spinner'
import { getStorefronts } from '@/api/store'
import { ES_BASE, ES_STOREFRONT_SLUG } from '@/utils/explorerSite'

const Store = lazy(() => import('@/pages/Store'))

/**
 * The Explorer Series shop. While the storefront is hidden (Store Admin >
 * Storefronts > Hide storefront) the page sends visitors to the About page
 * instead of showing an empty shop.
 */
export default function ExplorerShop() {
  const [open, setOpen] = useState(null)
  useEffect(() => {
    let alive = true
    getStorefronts()
      .then((data) => { if (alive) setOpen((data?.storefronts || []).some((s) => s.slug === ES_STOREFRONT_SLUG)) })
      .catch(() => { if (alive) setOpen(false) })
    return () => { alive = false }
  }, [])
  if (open === null) return <Spinner className="py-20" />
  if (!open) return <Navigate to={ES_BASE} replace />
  return <Store storefrontSlug={ES_STOREFRONT_SLUG} />
}
