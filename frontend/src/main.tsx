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
  Waypoints,
  Radar,
  X,
} from 'lucide-react'
import {
  api,
  ApiError,
  useRefresh,
  Environment,
  initialize,
  localSimulation,
  type Mode,
} from './api'
import { Loading, ErrorBox } from './common'
import { Devices, DeviceDetail, Diagnostics, RunDetail } from './Diagnostics'
import { Analysis, Assistant } from './Intelligence'
import './styles.css'
const Overview = lazy(() => import('./Overview'))
const Topology = lazy(() => import('./Topology'))
const VirtualLab = lazy(() => import('./VirtualLab'))
const Discovery = lazy(() => import('./Discovery'))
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
function Boot() {
  const q = useQuery({ queryKey: ['mode'], queryFn: initialize, staleTime: Infinity })
  if (q.error) return <ErrorBox error={q.error} retry={q.refetch} />
  if (!q.data) return <Loading />
  return (
    <Environment.Provider value={q.data}>
      <Layout {...q.data} />
    </Environment.Provider>
  )
}
function Layout({ mode, discovery }: Mode) {
  const simulated = mode !== 'local'
  const pages = [...links]
  pages.splice(3, 0, { path: '/lab', title: 'Virtual lab', icon: Waypoints })
  if (discovery) pages.splice(4, 0, { path: '/discovery', title: 'LAN discovery', icon: Radar })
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
  const title = pages.find((l) => l.path === '/' + location.pathname.split('/')[1])?.title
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
          {pages.map(({ path, title, icon: Icon }, i) => (
            <div key={path}>
              {(i === 0 || path === '/analysis') && (
                <div className="eyebrow">{i === 0 ? 'Workspace' : 'Intelligence'}</div>
              )}
              {path === '/lab' && !simulated ? (
                <a title={title} href="/dashboard/simulation/lab">
                  <Icon size={18} />
                  <span>{title}</span>
                </a>
              ) : (
                <NavLink title={title} onClick={() => setOpen(false)} end={path === '/'} to={path}>
                  <Icon size={18} />
                  <span>{title}</span>
                </NavLink>
              )}
            </div>
          ))}
        </nav>
        <div className="side-bottom">
          <div className="health">
            <div className="eyebrow">System health</div>
            {(simulated
              ? [['Simulator', online]]
              : [
                  ['Backend API', online],
                  ['Database', db],
                ]
            ).map(([name, ok]) => (
              <div key={String(name)}>
                <span>{name}</span>
                <small className={health.isPending ? '' : ok ? 'good' : 'bad'}>
                  <i />
                  {health.isPending ? 'Checking' : ok ? 'Online' : 'Unavailable'}
                </small>
              </div>
            ))}
          </div>
          {!simulated && (
            <a href="/docs" target="_blank" rel="noreferrer" title="API documentation">
              <BookOpen size={17} />
              <span>API docs</span>
              <ExternalLink className="ml-auto" size={14} />
            </a>
          )}
          {mode === 'local-simulation' && (
            <a href="/dashboard/">
              <ExternalLink size={16} />
              <span>Local live mode</span>
            </a>
          )}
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
            <span className="mode-indicator">
              <SquareTerminal size={15} />{' '}
              {mode === 'public-demo' ? 'Public demo' : simulated ? 'Virtual lab' : 'Local live'}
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
          {simulated && (
            <div className="simulation-banner">
              <Waypoints size={16} /> Simulation only · All devices, metrics and checks are
              synthetic. No real network access.
            </div>
          )}
          <Suspense fallback={<Loading />}>
            <Routes>
              <Route path="/" element={<Overview />} />
              <Route path="/devices" element={<Devices />} />
              <Route path="/devices/:id" element={<DeviceDetail />} />
              <Route path="/topology" element={<Topology />} />
              {simulated && <Route path="/lab" element={<VirtualLab />} />}
              {discovery && <Route path="/discovery" element={<Discovery />} />}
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
      <BrowserRouter basename={localSimulation ? '/dashboard/simulation' : '/dashboard'}>
        <Boot />
      </BrowserRouter>
    </QueryClientProvider>
  </StrictMode>,
)
