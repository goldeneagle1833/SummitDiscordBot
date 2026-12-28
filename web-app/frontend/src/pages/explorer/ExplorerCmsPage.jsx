import { Link } from 'react-router-dom'
import usePageTitle from '@/hooks/usePageTitle'
import Spinner from '@/components/ui/Spinner'
import { useAuth } from '@/context/AuthContext'
import { ES_PATHS } from '@/utils/explorerSite'
import useSiteContent from './useSiteContent'
import CmsSections from '@/components/explorer/CmsSections'

// Pages that are only admin-written sections (Edit site content picks the page).
export const CMS_PAGES = {
  membership: {
    key: 'membership_sections',
    title: 'Membership',
    kicker: 'Support the Series',
    empty: 'Membership details are coming soon.',
  },
  past_seasons: {
    key: 'past_seasons_sections',
    title: 'Past Seasons',
    kicker: 'Series history',
    empty: 'Stories from past seasons are coming soon.',
  },
}

export default function ExplorerCmsPage({ page, children }) {
  const info = CMS_PAGES[page]
  usePageTitle(`Explorer Series ${info.title.toLowerCase()}`)
  const { content, loaded } = useSiteContent()
  const { user } = useAuth()
  const isAdmin = !!(user && (user.is_explorer_admin || user.is_admin))
  const sections = (content[info.key] || []).filter((s) => !s.hidden)

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-end justify-between gap-3">
        <div>
          <p className="es-kicker">{info.kicker}</p>
          <h1 className="es-heading text-3xl sm:text-4xl font-bold mt-1">{info.title}</h1>
        </div>
        {isAdmin && (
          <Link to={`${ES_PATHS.content}?page=${page}`} className="es-btn-ghost !py-1.5 !px-3 text-sm">✎ Edit this page</Link>
        )}
      </div>
      {!loaded ? <Spinner className="py-12" /> : (
        sections.length ? <CmsSections sections={sections} /> : (
          <div className="es-card p-8 text-center es-muted">{info.empty}</div>
        )
      )}
      {children}
    </div>
  )
}
