import { useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import {
  Background,
  Controls,
  Handle,
  Position,
  ReactFlow,
  type NodeProps,
  type Node,
} from '@xyflow/react'
import '@xyflow/react/dist/style.css'
import { Link } from 'react-router-dom'
import {
  Activity,
  Monitor,
  Network,
  Pause,
  Play,
  Plus,
  RotateCcw,
  Router,
  Save,
  Server,
  Trash2,
} from 'lucide-react'
import { api, type Device, useOverview } from './api'
import { Button, Empty, ErrorBox, Loading, Panel, RunLink, Title } from './common'
import { RunButton } from './Diagnostics'
import './lab.css'

type Port = { address: string | null; enabled: boolean }
type Route = { destination: string; via: string }
type Machine = {
  id: string
  platform: Device['platform']
  x: number
  y: number
  interfaces: Port[]
  gateway: string | null
  routes: Route[]
  dns: boolean
  listener: boolean
  auth: boolean
  loss: number
  latency: number
}
type Wire = { left: string; a: number; right: string; b: number; up: boolean }
type Lab = { nodes: Machine[]; links: Wire[]; source: string | null; running: boolean }
type Finding = { device_id: string; summary: string; completed_at: string; run_ids: number[] }
const scenarios = {
  healthy: 'Healthy network',
  link: 'Link down',
  route: 'Missing default route',
  subnet: 'Incorrect subnet',
  dns: 'DNS failure',
  refused: 'TCP refused',
  auth: 'SSH authentication failure',
  loss: 'Packet loss & delay',
  empty: 'Empty network',
}
const roles = { linux: 'Linux host', cisco_ios: 'Router', sonic: 'SONiC switch' }
const icons = { linux: Monitor, cisco_ios: Router, sonic: Server }
const portName = (n: Machine, i: number) =>
  n.platform === 'sonic' ? 'Ethernet' + 4 * i : 'eth' + i
type MachineNode = Node<{ item: Machine; origin: boolean }, 'machine'>
function MachineCard({ data: { item, origin }, selected }: NodeProps<MachineNode>) {
  const Icon = icons[item.platform]
  return (
    <div className={'machine ' + (selected ? 'chosen' : '')}>
      <Handle type="target" position={Position.Left} />
      <div>
        <Icon size={18} />
        <b>{item.id}</b>
        {origin && <small>Source</small>}
      </div>
      <span>{roles[item.platform]}</span>
      <code>{item.interfaces[0].address}</code>
      <Handle type="source" position={Position.Right} />
    </div>
  )
}
const nodeTypes = { machine: MachineCard }
function MachineEditor({
  node,
  update,
  remove,
  used,
}: {
  node: Machine
  update: (patch: Partial<Machine>) => void
  remove: () => void
  used: Set<string>
}) {
  const port = (i: number, patch: Partial<Port>) =>
    update({ interfaces: node.interfaces.map((p, j) => (i === j ? { ...p, ...patch } : p)) })
  const route = (i: number, patch: Partial<Route>) =>
    update({ routes: node.routes.map((p, j) => (i === j ? { ...p, ...patch } : p)) })
  return (
    <div className="stack padded lab-form">
      <div className="actions">
        <b>{node.id}</b>
        <small>{roles[node.platform]}</small>
        <Button
          variant="ghost"
          size="icon"
          aria-label="Remove device"
          className="ml-auto"
          onClick={remove}
        >
          <Trash2 />
        </Button>
      </div>
      <h3>Interfaces · IPv4 / prefix</h3>
      {node.interfaces.map((p, i) => (
        <div key={i} className="port-row">
          <label>
            <input
              type="checkbox"
              checked={p.enabled}
              onChange={(e) => port(i, { enabled: e.target.checked })}
            />
            {portName(node, i)}
          </label>
          <input
            aria-label={portName(node, i) + ' address'}
            placeholder="10.0.1.1/24"
            value={p.address ?? ''}
            onChange={(e) => port(i, { address: e.target.value || null })}
          />
        </div>
      ))}
      <div className="actions">
        <Button
          variant="outline"
          size="sm"
          disabled={node.interfaces.length >= 4}
          onClick={() =>
            update({ interfaces: [...node.interfaces, { address: null, enabled: true }] })
          }
        >
          Add interface
        </Button>
        <Button
          variant="ghost"
          size="sm"
          disabled={
            node.interfaces.length === 1 || used.has(node.id + ':' + (node.interfaces.length - 1))
          }
          onClick={() => update({ interfaces: node.interfaces.slice(0, -1) })}
        >
          Remove last
        </Button>
      </div>
      <label>
        Default gateway
        <input
          aria-label="Default gateway"
          placeholder="Optional"
          value={node.gateway ?? ''}
          onChange={(e) => update({ gateway: e.target.value || null })}
        />
      </label>
      <h3>Static routes</h3>
      {node.routes.map((r, i) => (
        <div className="route-row" key={i}>
          <input
            aria-label="Destination prefix"
            placeholder="Network / prefix"
            value={r.destination}
            onChange={(e) => route(i, { destination: e.target.value })}
          />
          <input
            aria-label="Next hop"
            placeholder="Next hop"
            value={r.via}
            onChange={(e) => route(i, { via: e.target.value })}
          />
          <button
            aria-label="Remove route"
            onClick={() => update({ routes: node.routes.filter((_, j) => j !== i) })}
          >
            <Trash2 size={15} />
          </button>
        </div>
      ))}
      <Button
        variant="outline"
        size="sm"
        disabled={node.routes.length >= 6}
        onClick={() => update({ routes: [...node.routes, { destination: '', via: '' }] })}
      >
        Add route
      </Button>
      <h3>Services & impairment</h3>
      {(['dns', 'listener', 'auth'] as const).map((k) => (
        <label key={k}>
          <input
            type="checkbox"
            checked={node[k]}
            onChange={(e) => update({ [k]: e.target.checked })}
          />
          {{ dns: 'DNS record', listener: 'TCP listener', auth: 'SSH accepts authentication' }[k]}
        </label>
      ))}
      <div className="route-row">
        <label>
          Loss %
          <input
            type="number"
            min={0}
            max={100}
            value={node.loss}
            onChange={(e) => update({ loss: Number(e.target.value) })}
          />
        </label>
        <label>
          Delay (ms)
          <input
            type="number"
            min={1}
            max={2000}
            value={node.latency}
            onChange={(e) => update({ latency: Number(e.target.value) })}
          />
        </label>
      </div>
    </div>
  )
}
export default function VirtualLab() {
  const graph = useQuery({ queryKey: ['lab'], queryFn: () => api<Lab>('/lab') })
  const history = useQuery({
    queryKey: ['findings'],
    queryFn: () => api<Finding[]>('/lab/findings'),
    staleTime: 0,
  })
  const q = useOverview()
  const [draft, setDraft] = useState<Lab>()
  const [selected, select] = useState('h2')
  const [scenario, setScenario] = useState('healthy')
  const [kind, setKind] = useState<Machine['platform']>('linux')
  const [from, setFrom] = useState('')
  const [to, setTo] = useState('')
  const client = useQueryClient()
  const save = useMutation({
    mutationFn: (data: Lab | string) =>
      typeof data === 'string' ? api<Lab>('/lab/reset/' + data, {}) : api<Lab>('/lab', data, 'PUT'),
    onSuccess: async (lab, action) => {
      setDraft(undefined)
      setFrom('')
      setTo('')
      if (typeof action === 'string') select('h2')
      client.setQueryData(['lab'], lab)
      client.removeQueries({ queryKey: ['run'] })
      await Promise.all(
        ['runs', 'overview', 'findings'].map((k) => client.invalidateQueries({ queryKey: [k] })),
      )
    },
  })
  if (graph.error || q.error)
    return (
      <ErrorBox
        error={(graph.error ?? q.error)!}
        retry={() => {
          void graph.refetch()
          void q.refetch()
        }}
      />
    )
  const lab = draft ?? graph.data
  if (!lab || !q.data) return <Loading />
  const current = lab.nodes.find((n) => n.id === selected) ?? lab.nodes[0]
  const change = (patch: Partial<Lab>) => {
    if (!save.isPending) setDraft({ ...lab, ...patch })
  }
  const update = (patch: Partial<Machine>) =>
    change({ nodes: lab.nodes.map((n) => (n === current ? { ...n, ...patch } : n)) })
  const remove = () => {
    const nodes = lab.nodes.filter((n) => n !== current)
    change({
      nodes,
      links: lab.links.filter((l) => l.left !== current.id && l.right !== current.id),
      source: lab.source === current.id ? (nodes[0]?.id ?? null) : lab.source,
    })
    select(nodes[0]?.id ?? '')
  }
  const add = () => {
    let i = 1
    const prefix = kind === 'cisco_ios' ? 'router' : kind
    while (lab.nodes.some((n) => n.id === prefix + '-' + i)) i++
    const id = prefix + '-' + i
    const node: Machine = {
      id,
      platform: kind,
      x: (lab.nodes.length % 3) * 265,
      y: 290 + Math.floor(lab.nodes.length / 3) * 135,
      interfaces: [{ address: '10.1.' + lab.nodes.length + '.' + i + '/24', enabled: true }],
      gateway: null,
      routes: [],
      dns: true,
      listener: true,
      auth: true,
      loss: 0,
      latency: 2,
    }
    change({ nodes: [...lab.nodes, node], source: lab.source ?? id })
    select(id)
  }
  const used = new Set(lab.links.flatMap((l) => [l.left + ':' + l.a, l.right + ':' + l.b]))
  const ports = lab.nodes
    .flatMap((n) =>
      n.interfaces.map((_, i) => ({ key: n.id + ':' + i, title: n.id + ' · ' + portName(n, i) })),
    )
    .filter((p) => !used.has(p.key))
  const connect = () => {
    const [left, a] = from.split(':'),
      [right, b] = to.split(':')
    change({ links: [...lab.links, { left, a: Number(a), right, b: Number(b), up: true }] })
    setFrom('')
    setTo('')
  }
  const nodes: MachineNode[] = lab.nodes.map((n) => ({
    id: n.id,
    type: 'machine',
    position: { x: n.x, y: n.y },
    selected: n === current,
    data: { item: n, origin: n.id === lab.source },
  }))
  const edges = lab.links.map((l) => {
    const a = lab.nodes.find((n) => n.id === l.left)!,
      b = lab.nodes.find((n) => n.id === l.right)!
    const up = l.up && a.interfaces[l.a].enabled && b.interfaces[l.b].enabled
    return {
      id: l.left + ':' + l.a,
      source: l.left,
      target: l.right,
      type: 'smoothstep',
      label: portName(a, l.a) + ' ↔ ' + portName(b, l.b) + (up ? '' : ' · Down'),
      style: {
        stroke: up ? '#9cd15b' : '#fa8787',
        strokeDasharray: up ? '' : '5 5',
        strokeWidth: 2,
      },
      labelStyle: { fill: '#ddd' },
      labelBgStyle: { fill: '#22282a' },
    }
  })
  const reset = (name: string) => {
    if (window.confirm('Replace this lab and clear its simulated history?')) save.mutate(name)
  }
  return (
    <>
      <Title
        title="Virtual lab"
        description="Build a routed IPv4 network. Drag devices to move them. Save edits before running a check."
      >
        <Button variant="outline" disabled={save.isPending} onClick={() => reset('healthy')}>
          <RotateCcw />
          Reset lab
        </Button>
        <Button
          variant="outline"
          disabled={!!draft || save.isPending}
          onClick={() => save.mutate({ ...lab, running: !lab.running })}
        >
          {lab.running ? <Pause /> : <Play />}
          {lab.running ? 'Stop' : 'Start'}
        </Button>
        {draft ? (
          <>
            <Button
              variant="ghost"
              disabled={save.isPending}
              onClick={() => {
                setDraft(undefined)
                save.reset()
              }}
            >
              Discard
            </Button>
            <Button disabled={save.isPending} onClick={() => save.mutate(lab)}>
              <Save />
              Save changes
            </Button>
          </>
        ) : lab.running && !save.isPending ? (
          <RunButton devices={q.data.devices} initial={current?.id} />
        ) : null}
      </Title>
      {save.error && <ErrorBox error={save.error} />}
      <div className="actions">
        <select
          aria-label="Fault scenario"
          value={scenario}
          onChange={(e) => setScenario(e.target.value)}
        >
          {Object.entries(scenarios).map(([k, v]) => (
            <option key={k} value={k}>
              {v}
            </option>
          ))}
        </select>
        <Button variant="outline" disabled={save.isPending} onClick={() => reset(scenario)}>
          Load scenario
        </Button>
        <small>Presets simulate four baseline checks to h2. Sessions last one hour.</small>
      </div>
      <div className="split lab-grid">
        <div className="stack">
          <Panel
            title={
              draft ? 'Unsaved changes' : lab.running ? 'Simulation running' : 'Simulation stopped'
            }
            action={
              <div className="actions">
                <select
                  aria-label="Device type"
                  value={kind}
                  onChange={(e) => setKind(e.target.value as Machine['platform'])}
                >
                  {Object.entries(roles).map(([k, v]) => (
                    <option key={k} value={k}>
                      {v}
                    </option>
                  ))}
                </select>
                <Button
                  variant="outline"
                  size="sm"
                  onClick={add}
                  disabled={lab.nodes.length >= 8 || save.isPending}
                >
                  <Plus />
                  Add device
                </Button>
              </div>
            }
          >
            <div className="flow lab-flow">
              {nodes.length ? (
                <ReactFlow
                  key={nodes.map((n) => n.id).join(',')}
                  colorMode="dark"
                  nodeTypes={nodeTypes}
                  nodes={nodes}
                  edges={edges}
                  nodesConnectable={false}
                  minZoom={0.12}
                  maxZoom={2}
                  deleteKeyCode={null}
                  fitView
                  onNodeClick={(_, n) => select(n.id)}
                  onNodesChange={(changes) => {
                    const moved = new Map<string, { x: number; y: number }>()
                    for (const c of changes) {
                      if (c.type === 'select' && c.selected) select(c.id)
                      if (c.type === 'position' && c.position)
                        moved.set(c.id, {
                          x: Math.round(c.position.x),
                          y: Math.round(c.position.y),
                        })
                    }
                    if (moved.size)
                      change({ nodes: lab.nodes.map((n) => ({ ...n, ...moved.get(n.id) })) })
                  }}
                >
                  <Background gap={18} />
                  <Controls showInteractive={false} />
                </ReactFlow>
              ) : (
                <Empty>Add a host, router or switch to get started.</Empty>
              )}
            </div>
            <footer className="flex-wrap">
              <Network size={15} />
              Probe source
              <select
                aria-label="Probe source"
                value={lab.source ?? ''}
                onChange={(e) => change({ source: e.target.value })}
              >
                {lab.nodes.map((n) => (
                  <option key={n.id}>{n.id}</option>
                ))}
              </select>
              <span className="ml-auto">
                {nodes.length}/8 devices · {edges.length}/12 links
              </span>
            </footer>
          </Panel>
          <Panel title="Point-to-point links">
            <div className="padded stack">
              {lab.links.map((l, i) => (
                <div className="actions" key={edges[i].id}>
                  <b>
                    {l.left} ↔ {l.right}
                  </b>
                  <small>{edges[i].label}</small>
                  <Button
                    variant="outline"
                    size="sm"
                    className="ml-auto"
                    onClick={() =>
                      change({ links: lab.links.map((v) => (v === l ? { ...l, up: !l.up } : v)) })
                    }
                  >
                    {l.up ? 'Disable' : 'Enable'}
                  </Button>
                  <Button
                    variant="ghost"
                    size="icon"
                    aria-label="Disconnect link"
                    onClick={() => change({ links: lab.links.filter((v) => v !== l) })}
                  >
                    <Trash2 />
                  </Button>
                </div>
              ))}
              <div className="actions">
                {[from, to].map((v, i) => (
                  <select
                    aria-label={i ? 'To interface' : 'From interface'}
                    key={i}
                    value={v}
                    onChange={(e) => (i ? setTo : setFrom)(e.target.value)}
                  >
                    <option value="">{i ? 'To interface' : 'From interface'}</option>
                    {ports.map((p) => (
                      <option key={p.key} value={p.key}>
                        {p.title}
                      </option>
                    ))}
                  </select>
                ))}
                <Button
                  variant="outline"
                  onClick={connect}
                  disabled={
                    edges.length >= 12 ||
                    !ports.some((p) => p.key === from) ||
                    !ports.some((p) => p.key === to) ||
                    from.split(':')[0] === to.split(':')[0]
                  }
                >
                  Connect
                </Button>
              </div>
              <p>
                Add a free interface at each end. Use different addresses on a shared subnet.
                Routers and SONiC switches forward between networks. Linux hosts are endpoints.
              </p>
            </div>
          </Panel>
        </div>
        <div className="stack">
          <Panel
            title="Device configuration"
            action={
              current && (
                <select
                  aria-label="Configure device"
                  value={current.id}
                  onChange={(e) => select(e.target.value)}
                >
                  {lab.nodes.map((n) => (
                    <option key={n.id} value={n.id}>
                      {n.id}
                    </option>
                  ))}
                </select>
              )
            }
          >
            {current ? (
              <MachineEditor node={current} used={used} update={update} remove={remove} />
            ) : (
              <Empty>No simulated devices.</Empty>
            )}
          </Panel>
          <Panel
            title="Analysis history"
            action={
              <Link className="textlink" to="/diagnostics">
                <Activity size={15} /> All runs
              </Link>
            }
          >
            <div className="padded stack">
              {history.error ? (
                <ErrorBox error={history.error} />
              ) : history.data?.length ? (
                history.data.map((f, i) => (
                  <div key={i}>
                    <b>{f.device_id}</b> · {new Date(f.completed_at).toLocaleTimeString()}
                    <p>{f.summary}</p>
                    <div className="actions">
                      {f.run_ids.map((id) => (
                        <RunLink id={id} key={id} />
                      ))}
                    </div>
                  </div>
                ))
              ) : (
                <p>Analyze a device to save a finding.</p>
              )}
              {current && !draft && (
                <Button variant="outline" asChild>
                  <Link to={'/analysis?device=' + current.id}>Analyze {current.id}</Link>
                </Button>
              )}
            </div>
          </Panel>
        </div>
      </div>
    </>
  )
}
