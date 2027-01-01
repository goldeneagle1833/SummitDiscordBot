import { lazy, Suspense, useEffect, useRef } from 'react'
import { createBrowserRouter, RouterProvider, Navigate, Outlet, useLocation } from 'react-router-dom'
import { AuthProvider, useAuth } from '@/context/AuthContext'
import WelcomeSetupModal from '@/components/layout/WelcomeSetupModal'
import Nav from '@/components/layout/Nav'
import Footer from '@/components/layout/Footer'
import QueueMatchWatcher from '@/components/deck/QueueMatchWatcher'
import AdminGuard from '@/components/layout/AdminGuard'
import StoreAdminGuard from '@/components/layout/StoreAdminGuard'
import ModeratorGuard from '@/components/layout/ModeratorGuard'
import LoginGuard from '@/components/layout/LoginGuard'
import ExplorerAdminGuard from '@/components/layout/ExplorerAdminGuard'
import ArticleReviewerGuard from '@/components/layout/ArticleReviewerGuard'
import Spinner from '@/components/ui/Spinner'
import { ES_BASE, ES_PATHS } from '@/utils/explorerSite'

/**
 * A page loaded on demand. After a deploy, a tab opened earlier still asks for
 * the old page files, which are gone; reload once to pick up the new build.
 */
function lazyPage(load) {
  return lazy(() => load().catch((err) => {
    let reloaded = false
    try { reloaded = sessionStorage.getItem('page-chunk-reload') === '1' } catch { /* storage blocked */ }
    if (!reloaded) {
      try { sessionStorage.setItem('page-chunk-reload', '1') } catch { /* storage blocked */ }
      window.location.reload()
      return new Promise(() => {})
    }
    throw err
  }).then((mod) => {
    try { sessionStorage.removeItem('page-chunk-reload') } catch { /* storage blocked */ }
    return mod
  }))
}

// Phase 3: Core data pages
const Leaderboard = lazyPage(() => import('@/pages/Leaderboard'))
const LimitedLeaderboard = lazyPage(() => import('@/pages/LimitedLeaderboard'))
const Player = lazyPage(() => import('@/pages/Player'))
const MyProfile = lazyPage(() => import('@/pages/MyProfile'))
const DeckStats = lazyPage(() => import('@/pages/DeckStats'))
const PlayerAvatar = lazyPage(() => import('@/pages/PlayerAvatar'))
const Matches = lazyPage(() => import('@/pages/Matches'))
const DeckSnapshot = lazyPage(() => import('@/pages/DeckSnapshot'))
const DeckBuilderBuild = lazyPage(() => import('@/pages/DeckBuilderBuild'))
const DeckBuilderNew = lazyPage(() => import('@/pages/DeckBuilderNew'))
const SavedDeckView = lazyPage(() => import('@/pages/SavedDeckView'))
const TokenCreator = lazyPage(() => import('@/pages/TokenCreator'))
const StreamOverlay = lazyPage(() => import('@/pages/StreamOverlay'))
const StreamOverlayControl = lazyPage(() => import('@/pages/StreamOverlayControl'))

// Phase 4: Events & Decks
const Events = lazyPage(() => import('@/pages/Events'))
const Search = lazyPage(() => import('@/pages/Search'))
const Brackets = lazyPage(() => import('@/pages/Brackets'))
const Bracket = lazyPage(() => import('@/pages/Bracket'))
const MyBrackets = lazyPage(() => import('@/pages/MyBrackets'))
const Standings = lazyPage(() => import('@/pages/Standings'))
const EventDetail = lazyPage(() => import('@/pages/EventDetail'))
const EventCompare = lazyPage(() => import('@/pages/EventCompare'))
const Stats = lazyPage(() => import('@/pages/Stats'))
const StatsEvent = lazyPage(() => import('@/pages/StatsEvent'))
const DeckDetail = lazyPage(() => import('@/pages/DeckDetail'))
const DeckRecommendations = lazyPage(() => import('@/pages/DeckRecommendations'))
const DeckArchetypes = lazyPage(() => import('@/pages/DeckArchetypes'))

// Phase 5: Cards & Avatars
const Avatars = lazyPage(() => import('@/pages/Avatars'))
const AvatarDetail = lazyPage(() => import('@/pages/AvatarDetail'))
const AvatarTopPlayers = lazyPage(() => import('@/pages/AvatarTopPlayers'))
const EloBreakdownMatches = lazyPage(() => import('@/pages/EloBreakdownMatches'))
const CardDetail = lazyPage(() => import('@/pages/CardDetail'))
const CardStats = lazyPage(() => import('@/pages/CardStats'))
const Elements = lazyPage(() => import('@/pages/Elements'))
// Phase 6: Content & Interactive
import Home from '@/pages/Home'
const About = lazyPage(() => import('@/pages/About'))
const Contact = lazyPage(() => import('@/pages/Contact'))
const SummitFormat = lazyPage(() => import('@/pages/SummitFormat'))
const Help = lazyPage(() => import('@/pages/Help'))
const Privacy = lazyPage(() => import('@/pages/Privacy'))
const Terms = lazyPage(() => import('@/pages/Terms'))
const DataTerms = lazyPage(() => import('@/pages/DataTerms'))
const DeckHelp = lazyPage(() => import('@/pages/DeckHelp'))
const Community = lazyPage(() => import('@/pages/Community'))
const Articles = lazyPage(() => import('@/pages/Articles'))
const ArticleDetail = lazyPage(() => import('@/pages/ArticleDetail'))
const ArticleEditor = lazyPage(() => import('@/pages/ArticleEditor'))
const MyArticles = lazyPage(() => import('@/pages/MyArticles'))
const ArticlesReview = lazyPage(() => import('@/pages/admin/ArticlesReview'))
const LifeCounter = lazyPage(() => import('@/pages/LifeCounter'))
const FunStats = lazyPage(() => import('@/pages/FunStats'))
const YearInReview = lazyPage(() => import('@/pages/YearInReview'))
const Guilds = lazyPage(() => import('@/pages/Guilds'))
const GuildDetail = lazyPage(() => import('@/pages/GuildDetail'))
const GuildJoin = lazyPage(() => import('@/pages/GuildJoin'))
const FartLeaderboard = lazyPage(() => import('@/pages/FartLeaderboard'))
const Rumble = lazyPage(() => import('@/pages/Rumble'))
const DeckBuilder = lazyPage(() => import('@/pages/DeckBuilder'))
const Login = lazyPage(() => import('@/pages/Login'))
const Store = lazyPage(() => import('@/pages/Store'))
const StoreCheckout = lazyPage(() => import('@/pages/StoreCheckout'))
const StorePrivateProduct = lazyPage(() => import('@/pages/StorePrivateProduct'))
const FindPlayer = lazyPage(() => import('@/pages/FindPlayer'))
const FindPerson = lazyPage(() => import('@/pages/FindPerson'))
const StoreSuccess = lazyPage(() => import('@/pages/StoreSuccess'))
const MyCoaching = lazyPage(() => import('@/pages/MyCoaching'))
const CoachingPartnerSetup = lazyPage(() => import('@/pages/CoachingPartnerSetup'))
const SellerSetup = lazyPage(() => import('@/pages/SellerSetup'))
const StoreCancelled = lazyPage(() => import('@/pages/StoreCancelled'))
const MyOrders = lazyPage(() => import('@/pages/MyOrders'))
const Feedback = lazyPage(() => import('@/pages/Feedback'))

const ExplorerStandings = lazyPage(() => import('@/pages/ExplorerStandings'))

// Phase 7: Admin
const AdminHub = lazyPage(() => import('@/pages/admin/AdminHub'))
const PilotsAdmin = lazyPage(() => import('@/pages/admin/PilotsAdmin'))
const AuditLog = lazyPage(() => import('@/pages/admin/AuditLog'))
const StoreAdmin = lazyPage(() => import('@/pages/admin/StoreAdmin'))
const ModTools = lazyPage(() => import('@/pages/ModTools'))
const ModPlayer = lazyPage(() => import('@/pages/ModPlayer'))
const StoreOrderPrint = lazyPage(() => import('@/pages/admin/StoreOrderPrint'))
const StoreOrderBulkPrint = lazyPage(() => import('@/pages/admin/StoreOrderBulkPrint'))
const ActiveConnections = lazyPage(() => import('@/pages/admin/ActiveConnections'))
const UniqueUsers = lazyPage(() => import('@/pages/admin/UniqueUsers'))
const SessionAnalytics = lazyPage(() => import('@/pages/admin/SessionAnalytics'))
const ExternalMatchesAdmin = lazyPage(() => import('@/pages/admin/ExternalMatches'))
const ChartDetail = lazyPage(() => import('@/pages/admin/ChartDetail'))
const Monitoring = lazyPage(() => import('@/pages/admin/Monitoring'))
const BotTraffic = lazyPage(() => import('@/pages/admin/BotTraffic'))
const ViewCounts = lazyPage(() => import('@/pages/admin/ViewCounts'))
const PageActivity = lazyPage(() => import('@/pages/admin/PageActivity'))
const DeckBuilderUsage = lazyPage(() => import('@/pages/admin/DeckBuilderUsage'))
const YearReviewStats = lazyPage(() => import('@/pages/admin/YearReviewStats'))
const Deploys = lazyPage(() => import('@/pages/admin/Deploys'))
const NewFeaturesAdmin = lazyPage(() => import('@/pages/admin/NewFeaturesAdmin'))
const NewFeatures = lazyPage(() => import('@/pages/NewFeatures'))
const SavedSearches = lazyPage(() => import('@/pages/admin/SavedSearches'))
const SearchStyles = lazyPage(() => import('@/pages/admin/SearchStyles'))
const BracketsAdmin = lazyPage(() => import('@/pages/admin/BracketsAdmin'))
const UserProfiles = lazyPage(() => import('@/pages/admin/UserProfiles'))
const ExplorerApplications = lazyPage(() => import('@/pages/admin/ExplorerApplications'))
const ExplorerCalendar = lazyPage(() => import('@/pages/admin/ExplorerCalendar'))
const MetaReportsAdmin = lazyPage(() => import('@/pages/admin/MetaReports'))
const HomePromosAdmin = lazyPage(() => import('@/pages/admin/HomePromos'))
const PaperBadgesAdmin = lazyPage(() => import('@/pages/admin/PaperBadges'))
const EventsAdmin = lazyPage(() => import('@/pages/admin/EventsAdmin'))
const MetaReport = lazyPage(() => import('@/pages/MetaReport'))
const MetaReportEmail = lazyPage(() => import('@/pages/MetaReportEmail'))
const ExplorerApply = lazyPage(() => import('@/pages/ExplorerApply'))
// Explorer Series mini-site (its own header, menu and look under /explorer-series)
const ExplorerSiteLayout = lazyPage(() => import('@/components/explorer/ExplorerSiteLayout'))
const ExplorerHome = lazyPage(() => import('@/pages/explorer/ExplorerHome'))
const ExplorerEvents = lazyPage(() => import('@/pages/explorer/ExplorerEvents'))
const ExplorerAdminHome = lazyPage(() => import('@/pages/explorer/ExplorerAdminHome'))
const ExplorerContentEditor = lazyPage(() => import('@/pages/explorer/ExplorerContentEditor'))
const ExplorerFees = lazyPage(() => import('@/pages/explorer/ExplorerFees'))
const ExplorerCmsPage = lazyPage(() => import('@/pages/explorer/ExplorerCmsPage'))
const ExplorerShop = lazyPage(() => import('@/pages/explorer/ExplorerShop'))
const SeasonFeedback = lazyPage(() => import('@/pages/SeasonFeedback'))

// Error pages
import ErrorPage from '@/pages/ErrorPage'
import usePolling from '@/hooks/usePolling'
import { createPageActivityTracker, pageKey } from '@/utils/pageActivity'
import NotFound from '@/pages/NotFound'
import GuildsGate, { OldGuildsLink } from '@/components/guilds/GuildsGate'

function LazyPage({ children }) {
  return <Suspense fallback={<Spinner className="py-20" />}>{children}</Suspense>
}

const SESSION_ID = crypto.randomUUID?.() || Math.random().toString(36).slice(2)
const USER_TZ = Intl.DateTimeFormat().resolvedOptions().timeZone || null

// Heartbeat for the admin "Active Now" / Active Connections / Session
// Analytics numbers. Once a minute while the tab is visible and in use; it
// stops while the tab is hidden or nobody has touched it for 15 minutes, and
// starts again straight away when they come back.
function useHeartbeat(user) {
  const location = useLocation()
  const send = () => {
    const payload = { sid: SESSION_ID, path: location.pathname, timezone: USER_TZ }
    if (user && user.id) {
      payload.user_id = String(user.id)
      payload.username = user.username || null
    }
    const body = JSON.stringify(payload)
    if (navigator.sendBeacon) {
      navigator.sendBeacon('/api/analytics/heartbeat', new Blob([body], { type: 'application/json' }))
    } else {
      fetch('/api/analytics/heartbeat', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body, keepalive: true })
    }
  }
  usePolling(send, 60 * 1000, {
    idleMs: 15 * 60 * 1000,
    idleIntervalMs: 0,
    deps: [location.pathname, user],
  })
}

function usePageTracking(user) {
  const location = useLocation()
  const prevPath = useRef(null)
  useEffect(() => {
    const path = location.pathname
    if (path === prevPath.current) return
    prevPath.current = path
    const payload = { path, referrer: document.referrer || null, sid: SESSION_ID }
    if (user && user.id) {
      payload.user_id = String(user.id)
      payload.username = user.username || null
    }
    const body = JSON.stringify(payload)
    if (navigator.sendBeacon) {
      navigator.sendBeacon('/api/analytics/page-view', new Blob([body], { type: 'application/json' }))
    } else {
      fetch('/api/analytics/page-view', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body, keepalive: true })
    }
  }, [location.pathname, user])
}

// Time on page, scroll depth, next page and clicks (Admin > Page Activity).
// Off inside a frame, so the admin heat map preview doesn't count itself.
let pageActivityTracker = null
function usePageActivity() {
  const location = useLocation()
  const page = pageKey(location.pathname, location.search)
  useEffect(() => {
    if (window.top !== window.self) return
    if (!pageActivityTracker) pageActivityTracker = createPageActivityTracker({ sid: SESSION_ID })
    pageActivityTracker.setPage(page)
  }, [page])
}

function TrackingProvider({ children }) {
  const { user } = useAuth()
  usePageTracking(user || null)
  usePageActivity()
  useHeartbeat(user || null)
  return children
}

// Old links keep working: send them to the same page's new address, keeping
// any ?query (application ids, filters) and #hash.
function RedirectKeepQuery({ to }) {
  const { search, hash } = useLocation()
  return <Navigate to={`${to}${search}${hash}`} replace />
}

function ExplorerSite() {
  return (
    <AuthProvider>
      <TrackingProvider>
        <Suspense fallback={<Spinner className="py-20" />}>
          <ExplorerSiteLayout>
            <Suspense fallback={<Spinner className="py-20" />}>
              <Outlet />
            </Suspense>
          </ExplorerSiteLayout>
        </Suspense>
      </TrackingProvider>
    </AuthProvider>
  )
}

function Layout() {
  return (
    <AuthProvider>
      <TrackingProvider>
        {/* Room at the bottom for the phone tab bar */}
        <div className="min-h-screen flex flex-col pb-[calc(4rem+env(safe-area-inset-bottom))] md:pb-0">
          <Nav />
          <WelcomeSetupModal />
          <QueueMatchWatcher />
          <main className="flex-1 max-w-content mx-auto w-full px-4 py-6">
            {/* Pages load on demand, so a visit only downloads the page it opens */}
            <Suspense fallback={<Spinner className="py-20" />}>
              <Outlet />
            </Suspense>
          </main>
          <Footer />
        </div>
      </TrackingProvider>
    </AuthProvider>
  )
}

const router = createBrowserRouter([
  {
    element: <Layout />,
    children: [
      { path: '/', element: <Home /> },
      // Phase 3: Core data pages
      { path: '/elo', element: <Leaderboard /> },
      { path: '/elo/limited', element: <LimitedLeaderboard /> },
      { path: '/elo/global', element: <Leaderboard /> },
      { path: '/elo/server/:serverId', element: <Leaderboard /> },
      { path: '/season/:seasonId', element: <Navigate to="/elo" replace /> },
      // Short links to the Lavamancer vs Frostmage ladder (home page LM / FM tab)
      { path: '/precon', element: <Navigate to="/?ladder=precon#leaderboard" replace /> },
      { path: '/lmfm', element: <Navigate to="/?ladder=precon#leaderboard" replace /> },
      { path: '/player/:playerId', element: <Player /> },
      // The logged-in player's own profile, optionally with a panel open (/me/block-list)
      { path: '/me', element: <MyProfile /> },
      { path: '/me/:panel', element: <MyProfile /> },
      { path: '/match-history', element: <Matches /> },
      { path: '/deck-stats/:playerId', element: <DeckStats /> },
      { path: '/player/:playerId/avatar/:avatarName', element: <PlayerAvatar /> },
      { path: '/player/:playerId/decks/:fcDeckId', element: <DeckDetail /> },
      { path: '/deck-snapshot/:matchId/:playerId', element: <DeckSnapshot /> },
      // Phase 4: Events & Decks
      { path: '/standings', element: <Standings /> },
      { path: '/brackets', element: <Brackets /> },
      { path: '/brackets/manage', element: <MyBrackets /> },
      { path: '/brackets/:slug', element: <Bracket /> },
      { path: '/search', element: <Search /> },
      { path: '/top-8', element: <Events /> },
      { path: '/top-8/compare', element: <EventCompare /> },
      { path: '/top-8/:folder', element: <EventDetail /> },
      { path: '/stats', element: <Stats /> },
      { path: '/stats/:folder', element: <StatsEvent /> },
      { path: '/deck-rec', element: <DeckRecommendations /> },
      { path: '/deck-archetypes', element: <DeckArchetypes /> },
      { path: '/meta-report', element: <MetaReport /> },
      { path: '/meta-report/email', element: <MetaReportEmail /> },
      { path: '/meta-report/:slug', element: <MetaReport /> },
      { path: '/deck-rec/:deckId', element: <DeckDetail /> },
      // Phase 5: Cards & Avatars
      { path: '/avatars', element: <Avatars /> },
      { path: '/avatars/top-players', element: <AvatarTopPlayers /> },
      { path: '/avatar/:name', element: <AvatarDetail /> },
      { path: '/avatars/elo-matches', element: <EloBreakdownMatches /> },
      // The old all-cards name grid is retired; card pages link back to Card Stats.
      { path: '/cards', element: <Navigate to="/card-stats" replace /> },
      // Card Stats: Card Win Rates and Popular Cards merged (2026-11-03)
      { path: '/card-stats', element: <CardStats /> },
      { path: '/cards/played-winrates', element: <Navigate to="/card-stats" replace /> },
      { path: '/card/:name', element: <CardDetail /> },
      { path: '/elements', element: <Elements /> },
      // Phase 6: Content & Interactive
      { path: '/about', element: <About /> },
      { path: '/contact', element: <Contact /> },
      { path: '/summit-format', element: <SummitFormat /> },
      { path: '/help', element: <Help /> },
      { path: '/new-features', element: <NewFeatures /> },
      { path: '/privacy', element: <Privacy /> },
      { path: '/terms', element: <Terms /> },
      { path: '/data-terms', element: <DataTerms /> },
      { path: '/deck-help', element: <DeckHelp /> },
      { path: '/community', element: <Community /> },
      // Player articles (community blog)
      { path: '/articles', element: <Articles /> },
      { path: '/articles/new', element: <LoginGuard><ArticleEditor /></LoginGuard> },
      { path: '/articles/mine', element: <LoginGuard><MyArticles /></LoginGuard> },
      { path: '/articles/:id/edit', element: <LoginGuard><ArticleEditor /></LoginGuard> },
      { path: '/articles/:slug', element: <ArticleDetail /> },
      { path: '/admin/articles', element: <ArticleReviewerGuard><ArticlesReview /></ArticleReviewerGuard> },
      { path: '/life-counter', element: <LifeCounter /> },
      // The Explorer Series moved to its own mini-site (2026-11-11)
      { path: '/explorer', element: <RedirectKeepQuery to={ES_PATHS.standings} /> },
      { path: '/explorer/apply', element: <RedirectKeepQuery to={ES_PATHS.host} /> },
      { path: '/fun-stats', element: <FunStats /> },
      { path: '/year-in-review', element: <LoginGuard><YearInReview /></LoginGuard> },
      // Behind the "guilds" pilot (admins + players added on Admin > Pilots)
      // Shown to players as "Community Groups"; /guilds links (old invites) still work
      { path: '/groups', element: <GuildsGate><Guilds /></GuildsGate> },
      { path: '/groups/join/:code', element: <GuildsGate><GuildJoin /></GuildsGate> },
      { path: '/groups/:id', element: <GuildsGate><GuildDetail /></GuildsGate> },
      { path: '/guilds/*', element: <OldGuildsLink /> },
      { path: '/guilds', element: <OldGuildsLink /> },
      { path: '/rumble', element: <Rumble /> },
      // Omens hidden (Bruce, 2026-12-28): pages kept in the code, links send people home
      { path: '/card-points', element: <Navigate to="/" replace /> },
      { path: '/deck-builder', element: <DeckBuilder /> },
      { path: '/deck-builder/build', element: <DeckBuilderBuild /> },
      { path: '/deck-builder/new', element: <DeckBuilderNew /> },
      { path: '/decks/:deckId', element: <SavedDeckView /> },
      // Summit Token Creator, behind the token_creator pilot
      { path: '/token-creator', element: <TokenCreator /> },
      // OBS stream overlay control (admins); the overlay pages themselves are below, outside the site chrome
      { path: '/stream-overlay/control', element: <AdminGuard><StreamOverlayControl /></AdminGuard> },
      { path: '/secret-fart-leaderboard', element: <FartLeaderboard /> },
      { path: '/feedback', element: <Feedback /> },
      // Post-season survey: unlisted, the link goes out in the announcement
      { path: '/season-feedback', element: <SeasonFeedback /> },
      { path: '/login', element: <Login /> },
      // Popular Cards (was the creator-only Creator Stats page) merged into Card Stats
      { path: '/popular-cards', element: <Navigate to="/card-stats" replace /> },
      { path: '/creator', element: <Navigate to="/card-stats" replace /> },
      // Store (soft launch: public by direct link, not yet in the nav)
      { path: '/store', element: <Store /> },
      { path: '/store/checkout', element: <StoreCheckout /> },
      // Private (link only) listing, opened from its link or QR code
      { path: '/store/p/:token', element: <StorePrivateProduct /> },
      // Find a player at an in-person event (opened from a link or QR code)
      { path: '/find', element: <FindPlayer /> },
      { path: '/find/:token', element: <FindPerson /> },
      { path: '/store/success', element: <StoreSuccess /> },
      { path: '/store/cancelled', element: <StoreCancelled /> },
      { path: '/store/orders', element: <LoginGuard><MyOrders /></LoginGuard> },
      { path: '/coaching', element: <MyCoaching /> },
      { path: '/coaching/partner-setup', element: <CoachingPartnerSetup /> },
      { path: '/sell', element: <SellerSetup /> },
      // Storefront applications are closed; old links land on the store
      { path: '/store/apply', element: <Navigate to="/store" replace /> },
      { path: '/admin/store', element: <StoreAdminGuard><StoreAdmin /></StoreAdminGuard> },
      { path: '/mod-tools', element: <ModeratorGuard><ModTools /></ModeratorGuard> },
      { path: '/mod-tools/player/:userId', element: <ModeratorGuard><ModPlayer /></ModeratorGuard> },
      { path: '/admin', element: <AdminGuard><AdminHub /></AdminGuard> },
      { path: '/admin/audit-log', element: <AdminGuard><AuditLog /></AdminGuard> },
      { path: '/admin/pilots', element: <AdminGuard><PilotsAdmin /></AdminGuard> },
      { path: '/admin/active-connections', element: <AdminGuard><ActiveConnections /></AdminGuard> },
      { path: '/admin/unique-users', element: <AdminGuard><UniqueUsers /></AdminGuard> },
      { path: '/admin/session-analytics', element: <AdminGuard><SessionAnalytics /></AdminGuard> },
      { path: '/admin/external-matches', element: <AdminGuard><ExternalMatchesAdmin /></AdminGuard> },
      { path: '/admin/omens-matches', element: <Navigate to="/admin" replace /> },
      { path: '/admin/chart/:chartType', element: <AdminGuard><ChartDetail /></AdminGuard> },
      { path: '/admin/monitoring', element: <AdminGuard><Monitoring /></AdminGuard> },
      { path: '/admin/bots', element: <AdminGuard><BotTraffic /></AdminGuard> },
      { path: '/admin/views', element: <AdminGuard><ViewCounts /></AdminGuard> },
      { path: '/admin/page-activity', element: <AdminGuard><PageActivity /></AdminGuard> },
      { path: '/admin/deck-builder-usage', element: <AdminGuard><DeckBuilderUsage /></AdminGuard> },
      { path: '/admin/year-review-stats', element: <AdminGuard><YearReviewStats /></AdminGuard> },
      { path: '/admin/deploys', element: <AdminGuard><Deploys /></AdminGuard> },
      { path: '/admin/new-features', element: <AdminGuard><NewFeaturesAdmin /></AdminGuard> },
      { path: '/admin/searches', element: <AdminGuard><SavedSearches /></AdminGuard> },
      { path: '/admin/search-styles', element: <AdminGuard><SearchStyles /></AdminGuard> },
      { path: '/admin/events', element: <AdminGuard><EventsAdmin /></AdminGuard> },
      { path: '/admin/brackets', element: <AdminGuard><BracketsAdmin /></AdminGuard> },
      { path: '/admin/users', element: <AdminGuard><UserProfiles /></AdminGuard> },
      { path: '/admin/meta-reports', element: <AdminGuard><MetaReportsAdmin /></AdminGuard> },
      { path: '/admin/home-promos', element: <AdminGuard><HomePromosAdmin /></AdminGuard> },
      { path: '/admin/paper-badges', element: <AdminGuard><PaperBadgesAdmin /></AdminGuard> },
      { path: '/admin/explorer-applications', element: <RedirectKeepQuery to={ES_PATHS.applications} /> },
      { path: '/admin/explorer-calendar', element: <RedirectKeepQuery to={ES_PATHS.calendar} /> },
      // Error & 404
      { path: '/error', element: <ErrorPage /> },
      { path: '*', element: <NotFound /> },
    ],
  },
  // The Explorer Series mini-site: same app and login, its own chrome
  {
    path: ES_BASE,
    element: <ExplorerSite />,
    children: [
      { index: true, element: <ExplorerHome /> },
      { path: 'standings', element: <ExplorerStandings /> },
      { path: 'events', element: <ExplorerEvents /> },
      { path: 'navigators', element: <ExplorerApply /> },
      // Old "Host an event" address; Discord DMs and emails already sent link here
      { path: 'host', element: <RedirectKeepQuery to={`${ES_BASE}/navigators`} /> },
      { path: 'membership', element: <ExplorerCmsPage page="membership" /> },
      { path: 'past-seasons', element: <ExplorerCmsPage page="past_seasons" /> },
      { path: 'shop', element: <ExplorerShop /> },
      { path: 'admin', element: <ExplorerAdminGuard><ExplorerAdminHome /></ExplorerAdminGuard> },
      { path: 'admin/content', element: <ExplorerAdminGuard><ExplorerContentEditor /></ExplorerAdminGuard> },
      { path: 'admin/applications', element: <ExplorerAdminGuard><ExplorerApplications /></ExplorerAdminGuard> },
      { path: 'admin/calendar', element: <ExplorerAdminGuard><ExplorerCalendar /></ExplorerAdminGuard> },
      { path: 'admin/fees', element: <ExplorerAdminGuard><ExplorerFees /></ExplorerAdminGuard> },
      { path: '*', element: <Navigate to={ES_BASE} replace /> },
    ],
  },
  // OBS Browser Sources for live streams: no menu, see-through background
  {
    path: '/stream-overlay/card',
    element: <Suspense fallback={null}><StreamOverlay mode="card" /></Suspense>,
  },
  {
    path: '/stream-overlay/players',
    element: <Suspense fallback={null}><StreamOverlay mode="players" /></Suspense>,
  },
  {
    path: '/stream-overlay/scene',
    element: <Suspense fallback={null}><StreamOverlay mode="scene" /></Suspense>,
  },
  // Print views live outside the site chrome so only the form is printed
  {
    path: '/admin/store/orders/print',
    element: (
      <AuthProvider>
        <StoreAdminGuard><StoreOrderBulkPrint /></StoreAdminGuard>
      </AuthProvider>
    ),
  },
  {
    path: '/admin/store/orders/:id/print',
    element: (
      <AuthProvider>
        <StoreAdminGuard><StoreOrderPrint /></StoreAdminGuard>
      </AuthProvider>
    ),
  },
])

export default function App() {
  return <RouterProvider router={router} />
}
