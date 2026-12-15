import { StrictMode, Suspense, lazy, useState } from 'react'
import { createRoot } from 'react-dom/client'
import { QueryClient, QueryClientProvider, useIsFetching, useQuery } from '@tanstack/react-query'
import { BrowserRouter, Link, NavLink, Route, Routes, useLocation } from 'react-router-dom'
import {
  Activity,
  BookOpen,
  Boxes,
  BrainCircuit,
  ChevronRight,
  ChevronLeft,
  ExternalLink,
  LayoutDashboard,
  Menu,
  MessagesSquare,
  Network,
  PanelLeft,
  RefreshCw,
  Server,
  SquareTerminal,
  X,
} from 'lucide-react'
import { api, ApiError, useRefresh } from './api'
import { Loading } from './common'
import { Devices, DeviceDetail, Diagnostics, RunDetail } from './Diagnostics'
import { Analysis, Assistant } from './Intelligence'
import './styles.css'
const Overview = lazy(() => import('./Overview'))
const Topology = lazy(() => import('./Topology'))
const links = [
  { path: '/', title: 'Overview', icon: LayoutDashboard },
  { path: '/devices', title: 'Devices', icon: Server },
  { path: '/topology', title: 'Network topology', icon: Network },
  { path: '/diagnostics', title: 'Diagnostics', icon: Activity },
  { path: '/analysis', title: 'Root cause analysis', icon: BrainCircuit },
  { path: '/assistant', title: 'AI assistant', icon: MessagesSquare },
]
const client = new QueryClient({
  defaultOptions: {
    queries: { retry: false, staleTime: 15000, refetchOnWindowFocus: false },
    mutations: { retry: false },
  },
})
function Layout() {
  const [compact, setCompact] = useState(false)
  const [open, setOpen] = useState(false)
  const location = useLocation()
  const refresh = useRefresh()
  const fetching = useIsFetching()
  const health = useQuery({
    queryKey: ['health'],
    queryFn: () => api<{ status: string }>('/health'),
    refetchInterval: 30000,
  })
  const db = health.isSuccess
  const online = db || (health.error instanceof ApiError && health.error.status === 503)
  const title = links.find((l) => l.path === '/' + location.pathname.split('/')[1])?.title
  return (
    <div
      className={'app ' + (compact ? 'compact ' : '') + (open ? 'open' : '')}
      onKeyDown={(e) => {
        if (e.key === 'Escape') setOpen(false)
      }}
    >
      {open && (
        <button className="scrim" aria-label="Dismiss navigation" onClick={() => setOpen(false)} />
      )}
      <aside>
        <div className="brand">
          <Link to="/" onClick={() => setOpen(false)}>
            <Boxes strokeWidth={1.8} size={31} />
            <span>
              NetOps<b>AI</b>
            </span>
          </Link>
          <button className="mobile" aria-label="Close menu" onClick={() => setOpen(false)}>
            <X />
          </button>
        </div>
        <nav>
          {links.map(({ path, title, icon: Icon }, i) => (
            <div key={path}>
              {(i === 0 || i === 4) && (
                <div className="eyebrow">{i === 0 ? 'Workspace' : 'Intelligence'}</div>
              )}
              <NavLink title={title} onClick={() => setOpen(false)} end={path === '/'} to={path}>
                <Icon size={18} />
                <span>{title}</span>
              </NavLink>
            </div>
          ))}
        </nav>
        <div className="side-bottom">
          <div className="health">
            <div className="eyebrow">System health</div>
            {[
              ['Backend API', online],
              ['Database', db],
            ].map(([name, ok]) => (
              <div key={String(name)}>
                <span>{name}</span>
                <small className={health.isPending ? '' : ok ? 'good' : 'bad'}>
                  <i />
                  {health.isPending ? 'Checking' : ok ? 'Online' : 'Unavailable'}
                </small>
              </div>
            ))}
          </div>
          <a href="/docs" target="_blank" rel="noreferrer" title="API documentation">
            <BookOpen size={17} />
            <span>API docs</span>
            <ExternalLink className="ml-auto" size={14} />
          </a>
          <button
            className="collapse-btn"
            onClick={() => setCompact(!compact)}
            aria-label={compact ? 'Expand sidebar' : 'Collapse sidebar'}
          >
            {compact ? <ChevronRight size={17} /> : <ChevronLeft size={17} />}
            <span>Collapse sidebar</span>
          </button>
        </div>
      </aside>
      <div className="workspace">
        <header>
          <button className="mobile" aria-label="Open navigation" onClick={() => setOpen(true)}>
            <Menu size={20} />
          </button>
          <button
            className="desktop"
            aria-label="Toggle sidebar"
            onClick={() => setCompact(!compact)}
          >
            <PanelLeft size={18} />
          </button>
          <span className="crumb">Workspace</span>
          <ChevronRight className="crumb" size={14} />
          <strong>{title}</strong>
          <div className="ml-auto flex items-center gap-3">
            <span className="environment">
              <SquareTerminal size={15} /> Local environment
            </span>
            <span className="divider" />
            <span className={'health-dot ' + (db ? 'good' : health.isError ? 'bad' : '')}>
              <i />
              {health.isPending ? 'Checking' : db ? 'Connected' : 'Unavailable'}
            </span>
            <button title="Refresh data" aria-label="Refresh data" onClick={() => refresh()}>
              <RefreshCw size={16} className={fetching ? 'animate-spin' : ''} />
            </button>
          </div>
        </header>
        <main key={location.pathname}>
          <Suspense fallback={<Loading />}>
            <Routes>
              <Route path="/" element={<Overview />} />
              <Route path="/devices" element={<Devices />} />
              <Route path="/devices/:id" element={<DeviceDetail />} />
              <Route path="/topology" element={<Topology />} />
              <Route path="/diagnostics" element={<Diagnostics />} />
              <Route path="/diagnostics/:id" element={<RunDetail />} />
              <Route path="/analysis" element={<Analysis />} />
              <Route path="/assistant" element={<Assistant />} />
              <Route path="*" element={<Link to="/">Return to overview</Link>} />
            </Routes>
          </Suspense>
        </main>
      </div>
    </div>
  )
}
createRoot(document.getElementById('root')!).render(
  <StrictMode>
    <QueryClientProvider client={client}>
      <BrowserRouter basename="/dashboard">
        <Layout />
      </BrowserRouter>
    </QueryClientProvider>
  </StrictMode>,
)
