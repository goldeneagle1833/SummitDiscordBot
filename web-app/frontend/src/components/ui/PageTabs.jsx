import { Link, useLocation } from 'react-router-dom'

// Pill toggle that switches between sibling pages (each tab is its own route,
// so old links keep working and open the matching tab).
export default function PageTabs({ tabs, label, className = '' }) {
  const { pathname } = useLocation()
  return (
    // On phones the row scrolls sideways inside itself if the tabs still do
    // not fit, instead of widening the whole page.
    <nav aria-label={label} className={`flex overflow-x-auto -mx-4 px-4 sm:mx-0 sm:px-0 [scrollbar-width:none] ${className}`}>
      <div className="inline-flex flex-shrink-0 mx-auto gap-1 bg-bg-surface border border-border rounded-full p-1">
        {tabs.map(({ to, label: tabLabel }) => {
          const active = pathname === to
          return (
            <Link
              key={to}
              to={to}
              aria-current={active ? 'page' : undefined}
              className={`px-2.5 sm:px-4 py-1.5 rounded-full text-[13px] sm:text-sm whitespace-nowrap font-semibold transition-colors ${
                active ? 'bg-bg-elevated text-secondary' : 'text-text-muted hover:text-text'
              }`}
            >
              {tabLabel}
            </Link>
          )
        })}
      </div>
    </nav>
  )
}
