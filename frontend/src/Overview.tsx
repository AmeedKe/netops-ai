import { Link } from 'react-router-dom'
import { useState } from 'react'
import {
  ArrowRight,
  CheckCircle2,
  CircleX,
  Clock3,
  Radio,
  Server,
  Network,
  Monitor,
  Router,
} from 'lucide-react'
import { historyUrl, useOverview, useRuns, type Summary } from './api'
import { Button, ErrorBox, Loading, Panel, RunTable, Title } from './common'
import { RunButton } from './Diagnostics'
import { useSimulated } from './api'
import { Performance } from './Performance'
function Outcomes({ data }: { data: Summary }) {
  const total = data.successful + data.unsuccessful
  const pct = total ? (data.successful / total) * 100 : 0
  return (
    <Panel title="Diagnostic outcomes" className="outcomes">
      <div className="outcome-ring">
        <svg viewBox="0 0 120 120" aria-hidden>
          <circle
            cx="60"
            cy="60"
            r="51"
            stroke={data.unsuccessful ? 'var(--rose)' : 'var(--color-line)'}
          />
          <circle
            cx="60"
            cy="60"
            r="51"
            pathLength={100}
            stroke="var(--color-primary)"
            strokeDasharray={pct + ' 100'}
          />
        </svg>
        <div>
          <strong>{total ? Number(pct.toFixed(1)) + '%' : '—'}</strong>
          <p>Success rate</p>
        </div>
      </div>
      <div className="legend">
        <span>
          <i className="good" />
          Successful <b>{data.successful}</b>
        </span>
        <span>
          <i className="bad" />
          Unsuccessful <b>{data.unsuccessful}</b>
        </span>
      </div>
    </Panel>
  )
}
function Preview() {
  return (
    <Panel
      title="Lab topology"
      className="preview"
      action={
        <Link to="/topology" className="textlink">
          Explore <ArrowRight />
        </Link>
      }
    >
      <div className="map">
        <div className="map-row">
          {[Monitor, Router, Monitor].map((Icon, i) => (
            <div key={i}>
              <span>
                <Icon size={23} />
              </span>
              <b>{['h1', 'sw1', 'h2'][i]}</b>
              <p>{i === 1 ? 'SONiC' : 'Linux'}</p>
            </div>
          ))}
        </div>
      </div>
      <footer>
        <Network size={15} /> Documented links · No live discovery
      </footer>
    </Panel>
  )
}
export default function Overview() {
  const simulated = useSimulated()
  const [hours, setHours] = useState(24)
  const summary = useOverview(hours)
  const recent = useRuns(historyUrl(6))
  if (summary.isError) return <ErrorBox error={summary.error} retry={summary.refetch} />
  if (!summary.data) return <Loading />
  const d = summary.data
  const reachable = d.devices.filter((v) => v.reachability === 'reachable').length
  const total = d.successful + d.unsuccessful
  const cards = [
    {
      icon: Server,
      name: 'Registered devices',
      n: d.devices.length,
      note: 'Inventory',
      tone: 'blue',
      to: '/devices',
    },
    {
      icon: Radio,
      name: 'Reachable devices',
      n: reachable,
      note: 'Last 15 minutes',
      tone: 'teal',
      to: '/devices',
    },
    {
      icon: CheckCircle2,
      name: 'Successful checks',
      n: d.successful,
      note: 'Of ' + total + ' checks',
      tone: 'green',
      to: '/diagnostics?outcome=success',
    },
    {
      icon: CircleX,
      name: 'Unsuccessful checks',
      n: d.unsuccessful,
      note: 'Of ' + total + ' checks',
      tone: 'red',
      to: '/diagnostics?outcome=unsuccessful',
    },
  ]
  return (
    <>
      <Title title="Network overview" description="Device reachability and diagnostic performance.">
        <label className="period">
          <Clock3 size={15} />
          <select
            aria-label="Time window"
            value={hours}
            onChange={(e) => setHours(Number(e.target.value))}
          >
            <option value={1}>Last hour</option>
            <option value={24}>Last 24 hours</option>
            <option value={168}>Last 7 days</option>
          </select>
        </label>
        <RunButton devices={d.devices} />
      </Title>
      <div className="metrics">
        {cards.map(({ icon: Icon, name, n, note, tone, to }) => (
          <Link to={to} key={name} className="metric">
            <div>
              <span className={'tile ' + tone}>
                <Icon size={17} />
              </span>
              {name}
            </div>
            <div>
              <strong>{n}</strong>
              <small>{note}</small>
            </div>
          </Link>
        ))}
      </div>
      <div className="split">
        <Performance samples={d.samples} />
        <Outcomes data={d} />
      </div>
      <div className="split">
        <Panel
          title="Recent activity"
          action={
            <Button size="sm" variant="ghost" asChild>
              <Link to="/diagnostics">
                View all <ArrowRight />
              </Link>
            </Button>
          }
        >
          {recent.error ? (
            <ErrorBox error={recent.error} retry={recent.refetch} />
          ) : recent.data ? (
            <RunTable runs={recent.data} />
          ) : (
            <Loading />
          )}
        </Panel>
        {simulated ? (
          <Panel
            title="Virtual lab"
            action={
              <Link to="/lab" className="textlink">
                Edit lab <ArrowRight size={16} />
              </Link>
            }
          >
            <div className="stack padded">
              <p>Simulation inventory · Select a node to view its diagnostic history.</p>
              {d.devices.map((v) => (
                <Link key={v.device_id} to={'/devices/' + v.device_id} className="chip">
                  {v.device_id} · {v.host}
                </Link>
              ))}
            </div>
          </Panel>
        ) : (
          <Preview />
        )}
      </div>
      {!simulated && (
        <details className="panel padded">
          <summary>Start the real local SSH lab</summary>
          <p>
            Follow labs/docker/README.md to generate a dedicated key and pin both server keys. From
            labs/docker run docker compose up -d --build --wait. Import
            labs/docker/inventory.example.json using the backend CLI. Keep credentials in the
            backend environment.
          </p>
        </details>
      )}
    </>
  )
}
