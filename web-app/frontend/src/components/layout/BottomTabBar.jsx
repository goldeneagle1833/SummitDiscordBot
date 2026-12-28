import { useState, useEffect } from 'react'
import { Link, useLocation } from 'react-router-dom'

/*
 * Phone-only bottom tab bar: Home · Decks · Stats · Ranked · Menu.
 * Decks, Stats and Ranked open a short list of their pages (the same pages
 * as those menu sections); Menu opens the full ☰ menu, so every menu link
 * stays one tap further at most. No Play button: the site isn't a play app
 * (Bruce, 2026-12-28); playing a deck stays on deck pages.
 */
export const TAB_SECTIONS = {
  Decks: [
    { to: '/deck-rec', label: 'Sorcery Deck Rec' },
    { to: '/top-8', label: 'Top 8 Decks' },
    { to: '/deck-builder', label: 'Deck Visualizer' },
    { to: '/deck-archetypes', label: 'Deck Archetypes' },
  ],
  Stats: [
    { to: '/avatars', label: 'Avatars' },
    { to: '/meta-report', label: 'Meta Report' },
    { to: '/card-stats', label: 'Card Stats' },
    { to: '/elements', label: 'Element Winrates' },
    { to: '/fun-stats', label: 'Fun Stats' },
    { to: '/articles', label: 'Player Articles' },
  ],
  Ranked: [
    { to: '/elo', label: 'Rating Leaderboards' },
    { to: '/standings', label: 'Event Standings' },
    { to: '/brackets', label: 'Season Top Cut' },
    { to: '/match-history', label: 'Match History' },
    { to: '/rumble', label: 'Rumble' },
    { to: '/card-points', label: 'Omens' },
    { to: '/life-counter', label: 'Life Counter' },
  ],
}

// Full-screen tools hide the bar so it can't cover their controls
const HIDDEN_ON = ['/life-counter']

const ICONS = {
  Home: 'M3 11 L12 4 L21 11 V20 H3 Z',
  Decks: 'M5 7 H15 V21 H5 Z M9 3 H19 V17',
  Stats: 'M4 20 V12 M10 20 V5 M16 20 V9 M22 20 H2',
  Ranked: 'M8 21 H16 M12 17 V21 M6 4 H18 V9 A6 6 0 0 1 6 9 Z M6 6 H3 A3 3 0 0 0 6 10 M18 6 H21 A3 3 0 0 1 18 10',
  Menu: 'M4 7 H20 M4 12 H20 M4 17 H20',
}

function TabIcon({ name }) {
  return (
    <svg width="22" height="22" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
      <path d={ICONS[name]} />
    </svg>
  )
}

const inSection = (pathname, links) =>
  links.some(({ to }) => pathname === to || pathname.startsWith(`${to}/`))

export default function BottomTabBar({ onOpenMenu, menuOpen, isNew, menuHasNew }) {
  const { pathname } = useLocation()
  const [sheet, setSheet] = useState(null)

  // Close the sheet whenever the page changes
  useEffect(() => { setSheet(null) }, [pathname])

  if (HIDDEN_ON.includes(pathname)) return null

  const activeTab = menuOpen
    ? 'Menu'
    : sheet
      || (pathname === '/' ? 'Home'
        : Object.keys(TAB_SECTIONS).find((k) => inSection(pathname, TAB_SECTIONS[k])) || null)

  const tabCls = (name) =>
    `relative flex-1 flex flex-col items-center justify-center gap-0.5 min-h-[52px] text-[11px] font-semibold transition-colors ${
      activeTab === name ? 'text-secondary' : 'text-text-muted hover:text-text'
    }`
  const dot = <span className="absolute top-1.5 left-1/2 ml-2 w-2 h-2 rounded-full bg-white ring-2 ring-bg-surface" aria-hidden="true" />

  return (
    <>
      {sheet && (
        <>
          <div className="md:hidden fixed inset-0 bg-black/50 z-[880]" onClick={() => setSheet(null)} />
          <div
            role="dialog"
            aria-label={sheet}
            className="md:hidden fixed inset-x-0 z-[890] bg-bg-surface border-t border-border rounded-t-2xl px-4 pt-4 pb-3"
            style={{ bottom: 'calc(4rem + env(safe-area-inset-bottom))' }}
          >
            <div className="font-display text-xl text-text-primary mb-2">{sheet}</div>
            <ul className="divide-y divide-border">
              {TAB_SECTIONS[sheet].map(({ to, label }) => (
                <li key={to}>
                  <Link
                    to={to}
                    onClick={() => setSheet(null)}
                    className={`flex items-center justify-between py-3 text-base ${pathname === to ? 'text-secondary' : 'text-text-primary'}`}
                  >
                    <span className="flex items-center gap-2">
                      {label}
                      {isNew?.(to) && <span className="w-2 h-2 rounded-full bg-white" aria-label="new" />}
                    </span>
                    <span className="text-text-muted" aria-hidden="true">›</span>
                  </Link>
                </li>
              ))}
            </ul>
            <button
              type="button"
              onClick={() => { setSheet(null); onOpenMenu() }}
              className="mt-2 w-full text-left py-3 text-sm font-semibold text-secondary"
            >
              Everything else in the menu ›
            </button>
          </div>
        </>
      )}

      <nav
        aria-label="Main"
        className="md:hidden fixed inset-x-0 bottom-0 z-[900] bg-bg-surface border-t border-border flex"
        style={{ paddingBottom: 'env(safe-area-inset-bottom)' }}
      >
        <Link to="/" className={tabCls('Home')} onClick={() => setSheet(null)}>
          <TabIcon name="Home" />Home
        </Link>
        {Object.keys(TAB_SECTIONS).map((name) => (
          <button
            key={name}
            type="button"
            className={tabCls(name)}
            aria-expanded={sheet === name}
            onClick={() => setSheet(sheet === name ? null : name)}
          >
            <TabIcon name={name} />{name}
            {TAB_SECTIONS[name].some(({ to }) => isNew?.(to)) && dot}
          </button>
        ))}
        <button
          type="button"
          className={tabCls('Menu')}
          aria-label={menuHasNew ? 'Menu (new content)' : 'Menu'}
          onClick={() => { setSheet(null); onOpenMenu() }}
        >
          <TabIcon name="Menu" />Menu
          {menuHasNew && dot}
        </button>
      </nav>
    </>
  )
}
