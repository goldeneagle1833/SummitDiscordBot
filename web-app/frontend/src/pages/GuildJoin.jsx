import { useEffect, useState } from 'react'
import { Link, useNavigate, useParams } from 'react-router-dom'
import { getInvite, joinGuild } from '@/api/guilds'
import Spinner from '@/components/ui/Spinner'
import usePageTitle from '@/hooks/usePageTitle'
import { GuildEmblem, IdentityAvatarPicker } from '@/components/guilds/GuildBits'

// /guilds/join/:code — the page an invite link opens
export default function GuildJoin() {
  const { code } = useParams()
  const navigate = useNavigate()
  const [data, setData] = useState(null)
  const [error, setError] = useState(null)
  const [joining, setJoining] = useState(false)
  const [avatar, setAvatar] = useState('')
  usePageTitle(data?.group ? `Join ${data.group.name}` : 'Group invite')

  useEffect(() => {
    getInvite(code).then(setData).catch((e) => setError(e.message))
  }, [code])

  if (error) return <p className="text-red-400 text-sm text-center py-10">{error}</p>
  if (!data) return <Spinner className="py-16" />
  const g = data.group
  const here = `/groups/join/${code}`

  const join = () => {
    setJoining(true)
    setError(null)
    joinGuild(code, avatar).then((d) => navigate(`/groups/${d.group.id}`)).catch((e) => { setError(e.message); setJoining(false) })
  }

  const full = data.logged_in && !data.already_member && data.group_count >= data.max_groups

  return (
    <div className="max-w-md mx-auto py-6">
      <div className="bg-bg-surface border border-border rounded-lg overflow-hidden text-center">
        <div className="relative h-28 bg-gradient-to-br from-brand-panel to-bg-elevated">
          {g?.banner_url && <img src={g.banner_url} alt="" className="absolute inset-0 w-full h-full object-cover" />}
          <div className="absolute inset-0 bg-gradient-to-t from-bg-surface to-transparent" />
        </div>
        <div className="px-5 pb-6 -mt-12 relative flex flex-col items-center gap-2">
          {g && <GuildEmblem url={g.emblem_url} tag={g.tag} size="h-24 w-24" className="[&>span]:text-xl" />}
          <p className="text-xs uppercase tracking-wider text-text-muted mt-1">You're invited to join</p>
          <h1 className="font-display text-3xl text-secondary leading-tight">{g ? g.name : 'a group'}</h1>
          {g && <p className="text-sm text-text-muted">[{g.tag}] · {g.member_count} member{g.member_count === 1 ? '' : 's'}</p>}
          {g?.description && <p className="text-sm text-left whitespace-pre-line bg-bg-elevated/60 rounded p-3 w-full mt-2 line-clamp-6">{g.description}</p>}

          <div className="mt-4 w-full space-y-2">
            {data.problem ? (
              <p className="text-sm text-red-300">{data.problem}</p>
            ) : !data.logged_in ? (
              <Link to={`/login?next=${encodeURIComponent(here)}`} className="block w-full px-4 py-2.5 rounded-soft bg-brand-blue text-white font-medium hover:bg-brand-blue-light">
                Log in to join
              </Link>
            ) : data.already_member ? (
              <Link to={`/groups/${g.id}`} className="block w-full px-4 py-2.5 rounded-soft border border-border hover:border-secondary">
                You're already in this group. Open it
              </Link>
            ) : full ? (
              <p className="text-sm text-text-muted">
                You're in {data.max_groups} groups, the most you can be in. Leave one on its group page to join this one.
              </p>
            ) : (
              <>
              {data.avatars?.length > 0 && (
                <IdentityAvatarPicker avatars={data.avatars} taken={data.taken_avatars} value={avatar} onChange={setAvatar} className="text-left mb-2" />
              )}
              <button type="button" onClick={join} disabled={joining} className="w-full px-4 py-2.5 rounded-soft bg-brand-blue text-white font-medium hover:bg-brand-blue-light disabled:opacity-50">
                {joining ? 'Joining…' : `Join ${g.name}`}
              </button>
              </>
            )}
            {error && <p className="text-sm text-red-400">{error}</p>}
            <Link to="/groups" className="block text-xs text-text-muted hover:text-text pt-2">See all groups</Link>
          </div>
        </div>
      </div>
    </div>
  )
}
