import { lazy, Suspense, useState } from 'react'
import { useMutation, useQuery } from '@tanstack/react-query'
import { useSimulated } from './api'
import { Link, useNavigate, useParams, useSearchParams } from 'react-router-dom'
import {
  Activity,
  BrainCircuit,
  ChevronLeft,
  ChevronRight,
  Play,
  Search,
  Server,
} from 'lucide-react'
import {
  api,
  clock,
  date,
  devicePath,
  historyUrl,
  kinds,
  label,
  platforms,
  useOverview,
  useRefresh,
  useRuns,
  type Device,
  type Diagnostic,
  type Kind,
  type Run,
} from './api'
import {
  Back,
  Badge,
  Button,
  DeviceSelect,
  Dialog,
  Empty,
  ErrorBox,
  Loading,
  Panel,
  RunLink,
  RunTable,
  Title,
} from './common'

const Performance = lazy(() => import('./Performance').then((m) => ({ default: m.Performance })))
type Target = { devices: Device[]; initial?: string }
export function RunButton({ devices, initial }: Target) {
  const [shown, setShown] = useState(false)
  return (
    <>
      <Button onClick={() => setShown(true)} disabled={!devices.length}>
        <Play size={15} /> Run diagnostic
      </Button>
      {shown && <RunDialog devices={devices} initial={initial} close={() => setShown(false)} />}
    </>
  )
}
export function RunDialog({ devices, initial, close }: Target & { close: () => void }) {
  const simulated = useSimulated()
  const [id, setId] = useState(initial ?? devices[0]?.device_id)
  const [kind, setKind] = useState<Kind>('tcp')
  const [command, setCommand] = useState<Diagnostic['command']>()
  const device = devices.find((d) => d.device_id === id)
  const navigate = useNavigate()
  const refresh = useRefresh()
  const run = useMutation({
    mutationFn: (body: Diagnostic) => api<Run>(devicePath(id) + '/diagnostics', body),
    onSettled: () => {
      void refresh()
    },
    onSuccess: (data) => {
      close()
      navigate('/diagnostics/' + data.run_id)
    },
  })
  const disabled = !device || run.isPending || (kind === 'icmp' && !device.supports_icmp)
  return (
    <Dialog title="Run diagnostic" onClose={close}>
      <form
        className="stack"
        onSubmit={(e) => {
          e.preventDefault()
          if (!disabled)
            run.mutate({
              diagnostic_type: kind,
              ...(kind === 'ssh' ? { command: command ?? device.ssh_commands[0] } : {}),
            })
        }}
      >
        <p>
          Run one {simulated ? 'simulated' : 'live'}, read-only check. The result will be saved in
          diagnostic history.
        </p>
        <fieldset disabled={run.isPending} className="stack">
          <label>
            Registered device
            <DeviceSelect
              devices={devices}
              value={id}
              onChange={(v) => {
                setId(v)
                setCommand(undefined)
                setKind('tcp')
              }}
            />
          </label>
          {device && (
            <p className="mono">
              {platforms[device.platform]} · {device.host}:{device.port}
            </p>
          )}
          <div className="segmented">
            {kinds.map((k) => (
              <button
                key={k}
                type="button"
                aria-pressed={k === kind}
                disabled={k === 'icmp' && !device?.supports_icmp}
                onClick={() => setKind(k)}
              >
                {k.toUpperCase()}
              </button>
            ))}
          </div>
          {device && !device.supports_icmp && <p>ICMP requires a registered IPv4 address.</p>}
          {kind === 'ssh' && device && (
            <label>
              SSH diagnostic
              <select
                value={command ?? device.ssh_commands[0]}
                onChange={(e) => setCommand(e.target.value as Diagnostic['command'])}
              >
                {device.ssh_commands.map((c) => (
                  <option key={c} value={c}>
                    {label(c)}
                  </option>
                ))}
              </select>
            </label>
          )}
        </fieldset>
        {run.error && <ErrorBox error={run.error} />}
        <div className="actions justify-end">
          <Button type="button" variant="ghost" onClick={close}>
            Close
          </Button>
          <Button disabled={disabled} type="submit">
            <Play />
            {run.isPending ? 'Running…' : 'Run ' + kind.toUpperCase() + ' check'}
          </Button>
        </div>
      </form>
    </Dialog>
  )
}
export function Devices() {
  const simulated = useSimulated()
  const overview = useOverview()
  const [query, setQuery] = useState('')
  if (overview.error) return <ErrorBox error={overview.error} retry={overview.refetch} />
  if (!overview.data) return <Loading />
  const devices = overview.data.devices
  const items = devices.filter((d) =>
    [d.device_id, d.host, platforms[d.platform]]
      .join(' ')
      .toLowerCase()
      .includes(query.trim().toLowerCase()),
  )
  return (
    <>
      <Title
        title="Devices"
        description="Registered inventory and the latest reachability evidence from the last 15 minutes."
      >
        <RunButton devices={devices} />
      </Title>
      <Panel
        title={'Inventory · ' + devices.length}
        action={
          <label className="search">
            <Search size={16} />
            <input
              type="search"
              placeholder="Search devices"
              aria-label="Search devices"
              value={query}
              onChange={(e) => setQuery(e.target.value)}
            />
          </label>
        }
      >
        {items.length ? (
          <div className="scroll">
            <table>
              <thead>
                <tr>
                  <th>Device</th>
                  <th>Platform</th>
                  <th>Host</th>
                  <th>Port</th>
                  <th>Reachability</th>
                  <th>Evidence</th>
                  <th />
                </tr>
              </thead>
              <tbody>
                {items.map((d) => (
                  <tr key={d.device_id}>
                    <td>
                      <Link to={devicePath(d.device_id)}>
                        <Server size={16} />
                        {d.device_id}
                      </Link>
                    </td>
                    <td>{platforms[d.platform]}</td>
                    <td className="mono">{d.host}</td>
                    <td>{d.port}</td>
                    <td>
                      <Badge value={d.reachability} />
                    </td>
                    <td>{d.evidence_id ? <RunLink id={d.evidence_id} /> : '—'}</td>
                    <td>
                      <Link aria-label={'Open ' + d.device_id} to={devicePath(d.device_id)}>
                        <ChevronRight size={16} />
                      </Link>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        ) : (
          <Empty>
            {devices.length
              ? 'No matching devices.'
              : simulated
                ? 'Add a device in Virtual lab.'
                : 'Import a trusted inventory with the backend CLI to start.'}
          </Empty>
        )}
      </Panel>
      <p>
        Unconfirmed means the latest qualifying check failed. Unknown means there is no qualifying
        recent check. DNS alone does not confirm reachability.
      </p>
    </>
  )
}
export function DeviceDetail() {
  const id = useParams().id!
  const q = useOverview(24, id)
  if (q.error) return <ErrorBox error={q.error} retry={q.refetch} />
  if (!q.data) return <Loading />
  const device = q.data.devices.find((d) => d.device_id === id)
  if (!device) return <Empty>Unknown device.</Empty>
  return (
    <>
      <Back to="/devices">Devices</Back>
      <Title
        title={id}
        description={platforms[device.platform] + ' · ' + device.host + ':' + device.port}
      >
        <Button asChild variant="outline">
          <Link to={'/analysis?device=' + encodeURIComponent(id)}>
            <BrainCircuit />
            Analyze
          </Link>
        </Button>
        <RunButton devices={[device]} />
      </Title>
      <div className="split">
        <Suspense fallback={<Loading />}>
          <Performance samples={q.data.samples} />
        </Suspense>
        <Panel title="Device details">
          <div className="stack padded">
            <Badge value={device.reachability} />
            <p>Last 15 minutes {device.evidence_id && <RunLink id={device.evidence_id} />}</p>
            <strong>Available SSH diagnostics</strong>
            <p>{device.ssh_commands.map(label).join(' · ')}</p>
            <p>Performance window · 24 hours</p>
          </div>
        </Panel>
      </div>
      <History devices={[device]} fixed={id} />
    </>
  )
}
export function Diagnostics() {
  const simulated = useSimulated()
  const [params] = useSearchParams()
  const q = useOverview()
  const outcome = params.get('outcome')
  if (q.error) return <ErrorBox error={q.error} retry={q.refetch} />
  if (!q.data) return <Loading />
  return (
    <>
      <Title
        title="Diagnostics"
        description={
          simulated
            ? 'Run a simulation or inspect this session’s records.'
            : 'Run a live check or inspect stored diagnostic records.'
        }
      >
        <RunButton devices={q.data.devices} />
      </Title>
      <History
        devices={q.data.devices}
        initial={outcome === 'success' || outcome === 'unsuccessful' ? outcome : ''}
      />
    </>
  )
}
function History({ devices, fixed, initial = '' }: Target & { fixed?: string }) {
  const [page, setPage] = useState(0)
  const [id, setId] = useState(fixed ?? '')
  const [kind, setKind] = useState('')
  const [outcome, setOutcome] = useState(initial)
  const q = useRuns(historyUrl(11, page * 10, id, kind, outcome))
  return (
    <Panel
      title="Diagnostic history"
      action={
        <div className="actions">
          {!fixed && (
            <DeviceSelect
              devices={devices}
              value={id}
              placeholder="All devices"
              onChange={(v) => {
                setId(v)
                setPage(0)
              }}
            />
          )}
          <select
            value={kind}
            aria-label="Check type"
            onChange={(e) => {
              setKind(e.target.value)
              setPage(0)
            }}
          >
            <option value="">All checks</option>
            {kinds.map((k) => (
              <option value={k} key={k}>
                {k.toUpperCase()}
              </option>
            ))}
          </select>
          <select
            value={outcome}
            aria-label="Outcome"
            onChange={(e) => {
              setOutcome(e.target.value)
              setPage(0)
            }}
          >
            <option value="">All outcomes</option>
            <option value="success">Successful</option>
            <option value="unsuccessful">Unsuccessful</option>
          </select>
        </div>
      }
    >
      {q.error ? (
        <ErrorBox error={q.error} retry={q.refetch} />
      ) : q.data ? (
        <RunTable runs={q.data.slice(0, 10)} />
      ) : (
        <Loading />
      )}
      <footer>
        Page {page + 1}
        <div className="actions ml-auto">
          <Button
            variant="outline"
            size="sm"
            disabled={!page || q.isPending}
            onClick={() => setPage(page - 1)}
          >
            <ChevronLeft />
            Previous
          </Button>
          <Button
            variant="outline"
            size="sm"
            disabled={!q.data || q.data.length <= 10}
            onClick={() => setPage(page + 1)}
          >
            Next
            <ChevronRight />
          </Button>
        </div>
      </footer>
    </Panel>
  )
}
export function RunDetail() {
  const id = useParams().id!
  const q = useQuery({
    queryKey: ['run', id],
    queryFn: () => api<Run>('/diagnostics/' + encodeURIComponent(id)),
    enabled: /^[1-9]\d{0,9}$/.test(id),
  })
  if (!/^[1-9]\d{0,9}$/.test(id)) return <Empty>Invalid run ID.</Empty>
  if (q.error) return <ErrorBox error={q.error} retry={q.refetch} />
  if (!q.data) return <Loading />
  const r = q.data
  return (
    <>
      <Back to="/diagnostics">Diagnostics</Back>
      <Title
        title={r.diagnostic_type.toUpperCase() + ' · Run #' + r.run_id}
        description={
          date(r.completed_at) +
          ' · ' +
          clock(r.completed_at) +
          ' · ' +
          r.duration_ms.toFixed(1) +
          ' ms elapsed'
        }
      >
        <Button asChild variant="outline">
          <Link to={devicePath(r.device_id)}>
            <Server />
            {r.device_id}
          </Link>
        </Button>
        <Button asChild>
          <Link to={'/analysis?device=' + encodeURIComponent(r.device_id)}>
            <Activity />
            Analyze device
          </Link>
        </Button>
      </Title>
      <Panel title="Structured result" action={<Badge value={r.status} />}>
        <Result result={r.result} />
      </Panel>
    </>
  )
}
const metrics = [
  'simulated',
  'source',
  'target',
  'command',
  'parse_status',
  'truncated',
  'exit_status',
  'kernel_version',
  'uptime_minutes',
  'build_version',
  'commit_id',
  'ipv4_addresses',
  'ipv6_addresses',
  'connection_time_ms',
  'packets_sent',
  'packets_received',
  'packet_loss_percent',
  'min_rtt_ms',
  'avg_rtt_ms',
  'max_rtt_ms',
]
function text(v: unknown): string {
  if (Array.isArray(v)) return v.filter((x) => typeof x === 'string').join(', ') || '—'
  if (typeof v === 'number') return String(Number(v.toFixed(3)))
  return typeof v === 'boolean' || typeof v === 'string' ? String(v) : '—'
}
export function Result({ result }: { result: Run['result'] }) {
  const fields = metrics.filter((k) => result[k] != null)
  return (
    <>
      {fields.length ? (
        <dl className="details">
          {fields.map((k) => (
            <div key={k}>
              <dt>{label(k)}</dt>
              <dd>{text(result[k])}</dd>
            </div>
          ))}
        </dl>
      ) : (
        <Empty>No additional metrics recorded.</Empty>
      )}
      {(['interfaces', 'routes'] as const).map((key) => {
        const rows = result[key]
        const cols =
          key === 'interfaces'
            ? ['name', 'admin_status', 'oper_status', 'addresses']
            : ['destination', 'gateway', 'interface', 'link_down']
        if (!Array.isArray(rows) || !rows.length) return null
        return (
          <div className="scroll" key={key}>
            <table>
              <caption>{label(key)}</caption>
              <thead>
                <tr>
                  {cols.map((k) => (
                    <th key={k}>{label(k)}</th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {rows.map((row, i) => (
                  <tr key={i}>
                    {cols.map((k) => (
                      <td key={k}>{text(row?.[k])}</td>
                    ))}
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )
      })}
    </>
  )
}
