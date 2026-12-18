import usePageTitle from '@/hooks/usePageTitle'
import AdminCollapsible from '@/components/admin/AdminCollapsible'
import DashboardSection from '@/components/admin/DashboardSection'
import BannersSection from '@/components/admin/BannersSection'
import AdminActionsSection from '@/components/admin/AdminActionsSection'
import TransferHistorySection from '@/components/admin/TransferHistorySection'
import MatchNotesSection from '@/components/admin/MatchNotesSection'
import BlockedUsersSection from '@/components/admin/BlockedUsersSection'
import PlayerReportsSection from '@/components/admin/PlayerReportsSection'
import PlayerKudosSection from '@/components/admin/PlayerKudosSection'
import DataExportsSection from '@/components/admin/DataExportsSection'
import ApiUsageSection from '@/components/admin/ApiUsageSection'
import McpUsageSection from '@/components/admin/McpUsageSection'
import QueueSettingsSection from '@/components/admin/QueueSettingsSection'
import QueueVoiceChoicesSection from '@/components/admin/QueueVoiceChoicesSection'
import QueueWaitTimesSection from '@/components/admin/QueueWaitTimesSection'
import NoContestsSection from '@/components/admin/NoContestsSection'
import NavPicksSection from '@/components/admin/NavPicksSection'
import FavoriteCardPicksSection from '@/components/admin/FavoriteCardPicksSection'
import CardPointsSection from '@/components/admin/CardPointsSection'
import ReactionRolesSection from '@/components/admin/ReactionRolesSection'
import AuditLogTable from '@/components/admin/AuditLogTable'
import FeedbackKanban from '@/components/admin/FeedbackKanban'
import SeasonFeedbackSection from '@/components/admin/SeasonFeedbackSection'

export default function AuditLog() {
  usePageTitle('Admin Audit Log')

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-2xl font-display text-secondary">Admin Audit Log</h1>
        <p className="text-sm text-text-muted">History of all administrative actions</p>
      </div>
      <AdminCollapsible title="Feedback Board" subtitle="Community feedback submissions" defaultOpen>
        <FeedbackKanban />
      </AdminCollapsible>
      <AdminCollapsible title="Season Feedback" subtitle="Post-season survey responses and CSV export">
        <SeasonFeedbackSection />
      </AdminCollapsible>
      <AdminCollapsible title="Dashboard" subtitle="Community health and site analytics at a glance" defaultOpen>
        <DashboardSection />
      </AdminCollapsible>
      <AdminCollapsible title="Most Pinned Pages" subtitle="Which pages people add to their top bar with Customize">
        <NavPicksSection />
      </AdminCollapsible>
      <AdminCollapsible title="Favorite Card Picks" subtitle="Cards players pick as their favorite and least favorite, and how many times">
        <FavoriteCardPicksSection />
      </AdminCollapsible>
      <AdminCollapsible title="Matches with Notes" subtitle="All matches where players left a comment">
        <MatchNotesSection />
      </AdminCollapsible>
      <AdminCollapsible title="Promo Banners" subtitle="Manage home page promotional banners (order and on/off for every slide: Admin > Home Promos)">
        <BannersSection />
      </AdminCollapsible>
      <AdminCollapsible title="Transfer Account History" subtitle="Move all match history, ratings, and data from one account to another">
        <TransferHistorySection />
      </AdminCollapsible>
      <AdminCollapsible title="Card Points" subtitle="Assign point values to cards for deck budget restrictions">
        <CardPointsSection />
      </AdminCollapsible>
      <AdminCollapsible title="Reaction Roles" subtitle="Manage emoji reaction role assignments on Discord messages">
        <ReactionRolesSection />
      </AdminCollapsible>
      <AdminCollapsible title="Admin Actions" subtitle="Perform administrative operations">
        <AdminActionsSection />
      </AdminCollapsible>
      <AdminCollapsible title="Blocked Users" subtitle="All block records and player reports, with Mute, Ban and Timeout">
        <div className="space-y-6">
          <div className="space-y-2">
            <h3 className="text-sm font-semibold text-text-primary">Blocks</h3>
            <BlockedUsersSection />
          </div>
          <div className="space-y-2">
            <h3 className="text-sm font-semibold text-text-primary">Player Reports</h3>
            <p className="text-xs text-text-muted">Filed from the Report Player button on Discord match messages or from Play Sorcery Online. New blocks and reports are also DMed to the owner.</p>
            <PlayerReportsSection />
          </div>
        </div>
      </AdminCollapsible>
      <AdminCollapsible title="Player Kudos" subtitle="Positive player reports; these feed the homepage Player of the Day">
        <div className="space-y-2">
          <p className="text-xs text-text-muted">Given from the Give Kudos button on Discord match messages or from Play Sorcery Online. Hide one to keep it off the homepage.</p>
          <PlayerKudosSection />
        </div>
      </AdminCollapsible>
      <AdminCollapsible title="Queue Settings" subtitle="How many players have Voice-only, Tag me and Skill matching on or off">
        <QueueSettingsSection />
      </AdminCollapsible>
      <AdminCollapsible title="Queue Wait Times" subtitle="How long players wait in each queue before they get a game, by queue, hour of day and day">
        <QueueWaitTimesSection />
      </AdminCollapsible>
      <AdminCollapsible title="No Contest Games" subtitle="Play Sorcery Online no contests, who reported them and who queued again right away">
        <NoContestsSection />
      </AdminCollapsible>
      <AdminCollapsible title="Queue Voice Choices" subtitle="Which voice boxes players tick when they join a queue (both boxes count for both)">
        <QueueVoiceChoicesSection />
      </AdminCollapsible>
      <AdminCollapsible title="Data Exports" subtitle="Who downloaded their own data from Export my data, and how much">
        <DataExportsSection />
      </AdminCollapsible>
      <AdminCollapsible title="API Usage" subtitle="Calls to the open APIs (match history, player search, Staples), top callers and rate limits">
        <ApiUsageSection />
      </AdminCollapsible>
      <AdminCollapsible title="AI Apps (MCP)" subtitle="Tool calls from AI apps through the Summit connectors, public vs signed in, players and errors">
        <McpUsageSection />
      </AdminCollapsible>
      <AdminCollapsible title="Audit Log" subtitle="History of administrative actions">
        <AuditLogTable />
      </AdminCollapsible>
    </div>
  )
}
