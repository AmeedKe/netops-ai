import { useMutation, useQuery } from '@tanstack/react-query'
import { useState } from 'react'
import { Link } from 'react-router-dom'
import { Radar, Server } from 'lucide-react'
import { api, type Device, devicePath, platforms, useOverview, useRefresh } from './api'
import { Button, Dialog, Empty, ErrorBox, Loading, Panel, Title } from './common'

type Observation = { name: string; address: string; mac: string }
type Tables = {
  interfaces: { name: string; address: string; network: string; gateway: string | null }[]
  neighbors: Observation[]
}
export default function Discovery() {
  const info = useQuery({
    queryKey: ['discovery'],
    queryFn: () => api<Tables>('/discovery'),
    enabled: false,
  })
  const inventory = useOverview()
  const [chosen, setChosen] = useState<Observation>()
  const [platform, setPlatform] = useState<Device['platform']>('linux')
  const refresh = useRefresh()
  const approve = useMutation({
    mutationFn: (address: string) =>
      api<{ device_id: string }>('/discovery/import', { address, approved: true, platform }),
    onSuccess: () => {
      setChosen(undefined)
      void refresh()
    },
  })
  return (
    <>
      <Title
        title="LAN discovery"
        description="Only read tables on a network you are authorized to inspect. No address probes or device logins."
      >
        <Button disabled={info.isFetching} onClick={() => info.refetch()}>
          <Radar />
          Read local tables
        </Button>
      </Title>
      {info.isFetching ? (
        <Loading />
      ) : info.error ? (
        <ErrorBox error={info.error} retry={info.refetch} />
      ) : !info.data ? (
        <Panel title="Passive observations">
          <Empty>Choose Read local tables to view local IPv4 settings and cached neighbors.</Empty>
        </Panel>
      ) : (
        <>
          <Panel title="Local interfaces">
            <div className="scroll">
              <table>
                <thead>
                  <tr>
                    <th>Interface</th>
                    <th>IPv4 / prefix</th>
                    <th>Network</th>
                    <th>Default gateway</th>
                  </tr>
                </thead>
                <tbody>
                  {info.data.interfaces.map((r, i) => (
                    <tr key={i}>
                      <td>{r.name}</td>
                      <td>{r.address}</td>
                      <td>{r.network}</td>
                      <td>{r.gateway ?? '—'}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </Panel>
          <Panel title="Observed neighbors">
            <div className="padded stack">
              <p>
                Private IPv4 cache entries can be stale. They do not prove physical links or current
                availability.
              </p>
              {!info.data.neighbors.length && <Empty>No eligible cache entries.</Empty>}
              {info.data.neighbors.map((n, i) => {
                const device = inventory.data?.devices.find((d) => d.host === n.address)
                return (
                  <div key={i} className="actions">
                    <Server size={16} />
                    <b>{n.address}</b>
                    <small>
                      {n.mac} · {n.name}
                    </small>
                    {device ? (
                      <Link className="textlink ml-auto" to={devicePath(device.device_id)}>
                        {device.device_id}
                      </Link>
                    ) : (
                      <Button
                        variant="outline"
                        size="sm"
                        className="ml-auto"
                        disabled={!inventory.isSuccess}
                        onClick={() => {
                          approve.reset()
                          setChosen(n)
                        }}
                      >
                        Review import
                      </Button>
                    )}
                  </div>
                )
              })}
            </div>
          </Panel>
        </>
      )}
      <Panel title="Registered inventory">
        <div className="padded actions">
          {inventory.data?.devices.map((d) => (
            <Link className="chip" key={d.device_id} to={devicePath(d.device_id)}>
              {d.device_id} · {d.host}
            </Link>
          ))}
          {inventory.error && <ErrorBox error={inventory.error} />}
        </div>
      </Panel>
      {chosen && (
        <Dialog title="Approve inventory import" onClose={() => setChosen(undefined)}>
          <div className="stack">
            <b>{chosen.address} · port 22</b>
            <p>
              Confirm that this cached address belongs to an authorized device. The server will
              recheck the cache before saving. No diagnostic will run.
            </p>
            <select
              aria-label="Platform"
              value={platform}
              onChange={(e) => setPlatform(e.target.value as Device['platform'])}
            >
              {Object.entries(platforms).map(([k, v]) => (
                <option key={k} value={k}>
                  {v}
                </option>
              ))}
            </select>
            {approve.error && <ErrorBox error={approve.error} />}
            <Button disabled={approve.isPending} onClick={() => approve.mutate(chosen.address)}>
              Approve and import
            </Button>
          </div>
        </Dialog>
      )}
    </>
  )
}
