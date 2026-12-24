import { Link } from 'react-router-dom'
import usePageTitle from '@/hooks/usePageTitle'
import CreatorAccessPanel from '@/components/admin/CreatorAccessPanel'

// One menu link for the admin tools that used to be listed one by one in the
// hamburger menu. Every tool keeps its own page and address.
const SECTIONS = [
  {
    heading: 'Site',
    tools: [
      { to: '/admin/audit-log', label: 'Admin Log', blurb: 'Who changed what, and when.' },
      { to: '/admin/pilots', label: 'Pilots', blurb: 'Turn new features and test layouts on or off.' },
      { to: '/admin/monitoring', label: 'Monitoring', blurb: 'Site health and traffic.' },
      { to: '/admin/deploys', label: 'Deploys', blurb: 'Site releases and canary rollouts: which step, errors and speed, new vs live.' },
      { to: '/admin/views', label: 'View Counts', blurb: 'Most viewed profiles, articles, decks, events, cards and Avatars.' },
      { to: '/admin/page-activity', label: 'Page Activity', blurb: 'Time on each page, where people go next or leave, and a click heat map.' },
      { to: '/admin/deck-builder-usage', label: 'Deck Builder Usage', blurb: 'Who uses the deck builder, decks saved, imports, exports and copies.' },
      { to: '/admin/year-review-stats', label: 'Year in Review Stats', blurb: 'Players who opened their Year in Review, shares and notice closes.' },
      { to: '/admin/searches', label: 'Saved Searches', blurb: 'What people search for, and searches that found nothing.' },
      { to: '/admin/search-styles', label: 'Search Styles', blurb: 'What aggro, control and the other play styles mean to search.' },
      { to: '/admin/bots', label: 'Bot Traffic', blurb: 'Crawlers and scrapers, and block them from the site data.' },
      { to: '/admin/users', label: 'Users', blurb: 'Look up players and set roles.' },
    ],
  },
  {
    heading: 'Events and content',
    tools: [
      { to: '/admin/events', label: 'Events', blurb: 'Start, change and end the LM / FM precon ladder and its queue.' },
      { to: '/admin/brackets', label: 'Manage Top Cut', blurb: 'Create and run the season top cut bracket.' },
      { to: '/admin/new-features', label: 'New Features', blurb: 'Announce a new site feature in a bar under the menu.' },
      { to: '/admin/home-promos', label: 'Home Promos', blurb: 'Order the home page carousel and turn slides on or off.' },
      { to: '/admin/meta-reports', label: 'Meta Reports', blurb: 'Build and publish reports.' },
      { to: '/admin/paper-badges', label: 'Paper Tournament Badges', blurb: 'Match Top 8 finishes to player profiles.' },
      { to: '/admin/articles', label: 'Player Articles', blurb: 'Review, comment on and publish blog articles.' },
    ],
  },
]

export default function AdminHub() {
  usePageTitle('Admin')

  return (
    <div className="max-w-4xl mx-auto space-y-6">
      <div>
        <h1 className="text-2xl font-display text-secondary">Admin</h1>
        <p className="text-sm text-text-muted mt-1">Every admin tool in one place.</p>
      </div>
      {SECTIONS.map(({ heading, tools }) => (
        <section key={heading}>
          <h2 className="text-xs font-bold text-text-muted uppercase tracking-wider mb-2">{heading}</h2>
          <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 gap-3">
            {tools.map(({ to, label, blurb }) => (
              <Link
                key={to}
                to={to}
                className="block bg-bg-surface border border-border rounded-soft p-4 hover:border-accent-red/60 transition-colors"
              >
                <span className="block font-semibold text-text-primary">{label}</span>
                <span className="block text-sm text-text-muted mt-0.5">{blurb}</span>
              </Link>
            ))}
          </div>
        </section>
      ))}
      {/* Was at the bottom of the old Popular Cards page */}
      <CreatorAccessPanel />
    </div>
  )
}
