import { Link } from 'react-router-dom'
import usePageTitle from '@/hooks/usePageTitle'
import PageTabs from '@/components/ui/PageTabs'
import { HELP_TABS } from '@/utils/pageTabs'
import ContactForm from '@/components/ContactForm'

export const DISCORD_INVITE = 'https://discord.gg/ZDqHSK9VGx'

function Card({ title, children }) {
  return (
    <section className="bg-bg-surface border border-border rounded-soft p-5 space-y-2 text-sm leading-relaxed">
      <h2 className="text-base font-semibold text-text">{title}</h2>
      {children}
    </section>
  )
}

export default function Contact() {
  usePageTitle('Contact us')

  return (
    <div className="max-w-3xl mx-auto space-y-6">
      <PageTabs tabs={HELP_TABS} label="Help pages" />
      <div>
        <h1 className="text-2xl font-display text-secondary">Contact us</h1>
        <p className="text-sm text-text-muted mt-1">
          The quickest way to reach the Sorcerers Summit team is our Discord server. You can also
          send us a message below and we&apos;ll answer by email.
        </p>
      </div>

      <section className="bg-bg-surface border border-primary/50 rounded-soft p-5 flex flex-col sm:flex-row sm:items-center gap-4">
        <div className="flex-1 space-y-1 text-sm">
          <h2 className="text-base font-semibold text-text">Message us on Discord</h2>
          <p className="text-text-muted">
            Join the server and message any staff member.
          </p>
        </div>
        <a
          href={DISCORD_INVITE}
          target="_blank"
          rel="noopener noreferrer"
          className="inline-flex items-center justify-center gap-2 rounded bg-[#5865F2] px-5 py-2.5 text-sm font-semibold text-white hover:opacity-90 transition-opacity"
        >
          <svg width="18" height="18" viewBox="0 0 24 24" fill="currentColor" aria-hidden="true">
            <path d="M20.3 4.4A19.8 19.8 0 0015.4 3l-.6 1.3a18.4 18.4 0 00-5.6 0L8.6 3a19.7 19.7 0 00-4.9 1.4C.6 9 -.3 13.5.1 18a19.9 19.9 0 006 3l1.3-2.1a12.9 12.9 0 01-2-1l.5-.4a14.2 14.2 0 0012.2 0l.5.4c-.6.4-1.3.7-2 1l1.3 2.1a19.8 19.8 0 006-3c.5-5.2-.8-9.7-3.6-13.6zM8 15.3c-1.2 0-2.2-1.1-2.2-2.4S6.8 10.5 8 10.5s2.2 1.1 2.2 2.4-1 2.4-2.2 2.4zm8 0c-1.2 0-2.2-1.1-2.2-2.4s1-2.4 2.2-2.4 2.2 1.1 2.2 2.4-1 2.4-2.2 2.4z" />
          </svg>
          Join our Discord
        </a>
      </section>

      <ContactForm />

      <div className="grid gap-4 sm:grid-cols-2">
        <Card title="Store orders">
          <p className="text-text-muted">
            Questions about an order, shipping or a refund? Use the form above or message us on
            Discord, with your order number (it starts with SUM- and is in your receipt email).
          </p>
          <p>
            <Link to="/store/orders" className="text-primary hover:underline">See your orders</Link>
          </p>
        </Card>
        <Card title="Bugs and ideas">
          <p className="text-text-muted">
            Found something broken on the site or have an idea? Send it through the feedback form and
            it goes straight to the team.
          </p>
          <p>
            <Link to="/feedback" className="text-primary hover:underline">Send feedback</Link>
          </p>
        </Card>
        <Card title="Ranked games and reports">
          <p className="text-text-muted">
            Problems with a match, a result or another player? Message a moderator on Discord with
            the match details.
          </p>
          <p>
            <Link to="/help" className="text-primary hover:underline">Read the help page</Link>
          </p>
        </Card>
        <Card title="Events and partnerships">
          <p className="text-text-muted">
            Running an event, a store or a content channel and want to work with us? Message the team
            on Discord and tell us a bit about it.
          </p>
        </Card>
      </div>
    </div>
  )
}
