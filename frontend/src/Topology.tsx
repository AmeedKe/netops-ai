import { useState } from 'react'
import { Link } from 'react-router-dom'
import {
  Background,
  Controls,
  Handle,
  Position,
  ReactFlow,
  type Node,
  type NodeProps,
  type Edge,
} from '@xyflow/react'
import { Monitor, Router } from 'lucide-react'
import '@xyflow/react/dist/style.css'
import { devicePath, useOverview, type Device } from './api'
import { Badge, Button, ErrorBox, Loading, Panel, RunLink, Title } from './common'
const lab = [
  {
    id: 'sw1',
    platform: 'sonic',
    title: 'SONiC VS',
    ports: ['Ethernet0 · 192.0.2.1/30', 'Ethernet4 · 192.0.2.5/30'],
    x: 215,
    y: 20,
  },
  {
    id: 'h1',
    platform: 'linux',
    title: 'Linux host',
    ports: ['eth1 · 192.0.2.2/30'],
    x: 10,
    y: 290,
  },
  {
    id: 'h2',
    platform: 'linux',
    title: 'Linux host',
    ports: ['eth1 · 192.0.2.6/30'],
    x: 420,
    y: 290,
  },
]
type LabNode = Node<{ title: string; device?: Device }, 'lab'>
function Equipment({ id, data, selected }: NodeProps<LabNode>) {
  const sw = id === 'sw1'
  return (
    <div className={'equipment ' + (selected ? 'chosen' : '')}>
      <Handle type={sw ? 'source' : 'target'} position={sw ? Position.Bottom : Position.Top} />
      {sw ? <Router /> : <Monitor />}
      <b>
        {id} · {data.title}
      </b>
      <Badge value={data.device?.reachability ?? 'unregistered'} />
    </div>
  )
}
const nodeTypes = { lab: Equipment }
const edges: Edge[] = lab
  .slice(1)
  .map(({ id }, i) => ({
    id,
    source: 'sw1',
    target: id,
    type: 'smoothstep',
    label: 'Ethernet' + i * 4 + ' ↔ eth1',
    style: { stroke: '#8e9aa6', strokeWidth: 1.8 },
    labelStyle: { fill: '#d4dae0', fontSize: 13 },
    labelBgStyle: { fill: '#20252a' },
    labelBgPadding: [9, 6],
    labelBgBorderRadius: 5,
  }))
export default function Topology() {
  const q = useOverview()
  const [selected, setSelected] = useState('sw1')
  if (q.error) return <ErrorBox error={q.error} retry={q.refetch} />
  if (!q.data) return <Loading />
  const inventory = q.data.devices
  const nodes: LabNode[] = lab.map(({ id, platform, title, x, y }) => ({
    id,
    type: 'lab',
    selected: id === selected,
    position: { x, y },
    data: { title, device: inventory.find((d) => d.device_id === id && d.platform === platform) },
  }))
  const current = lab.find((n) => n.id === selected)!
  const device = nodes.find((n) => n.id === selected)?.data.device
  return (
    <>
      <Title
        title="Network topology"
        description="Documented Containerlab SONiC VS data plane. Links show intended wiring only."
      />
      <div className="split">
        <Panel title="netopsai-sonic" action={<span className="source">Lab definition</span>}>
          <div className="flow">
            <ReactFlow
              colorMode="dark"
              nodes={nodes}
              nodeTypes={nodeTypes}
              edges={edges}
              onNodeClick={(_, n) => setSelected(n.id)}
              onNodesChange={(changes) => {
                for (const change of changes) {
                  if (change.type === 'select' && change.selected) setSelected(change.id)
                }
              }}
              fitView
              fitViewOptions={{ padding: 0.18 }}
              minZoom={0.25}
              maxZoom={2}
              nodesDraggable={false}
              nodesConnectable={false}
              deleteKeyCode={null}
            >
              <Background gap={19} />
              <Controls showInteractive={false} />
            </ReactFlow>
          </div>
        </Panel>
        <Panel title="Selected node">
          <div className="padded stack">
            <h2>
              {current.id} · {current.title}
            </h2>
            <Badge value={device?.reachability ?? 'unregistered'} />
            {device?.evidence_id && (
              <div>
                Inventory evidence <RunLink id={device.evidence_id} />
              </div>
            )}
            <h3>Documented interfaces</h3>
            {current.ports.map((p) => (
              <p key={p} className="mono">
                {p}
              </p>
            ))}
            <p>
              Nodes match inventory by device ID and platform. Evidence describes the registered
              endpoint, not data-plane link health. Management links are omitted.
            </p>
            {device && (
              <Button variant="outline" asChild>
                <Link to={devicePath(device.device_id)}>Open registered device</Link>
              </Button>
            )}
          </div>
        </Panel>
      </div>
    </>
  )
}
