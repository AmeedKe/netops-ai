import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { cleanup, fireEvent, render, renderHook, screen, waitFor } from '@testing-library/react'
import { MemoryRouter } from 'react-router-dom'
import { afterEach, expect, it, vi } from 'vitest'
import type { ReactNode } from 'react'
import { Conversation, citationUrl, Analysis } from './Intelligence'
import { Devices, Diagnostics, Result, RunButton } from './Diagnostics'
import type { Device } from './api'
import { Environment, initialize, useHealth } from './api'
import Discovery from './Discovery'

const device: Device = {
  device_id: 'node1',
  host: '127.0.0.1',
  port: 2223,
  platform: 'linux',
  supports_icmp: true,
  created_at: '2026-01-01T00:00:00Z',
  reachability: 'unknown',
  evidence_id: null,
  ssh_commands: ['uptime', 'interfaces'],
}
const devices = [device, { ...device, device_id: 'node2', supports_icmp: false }]
const json = (data: unknown) =>
  Promise.resolve(
    new Response(JSON.stringify(data), { headers: { 'Content-Type': 'application/json' } }),
  )
function mount(component: ReactNode) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  return render(
    <QueryClientProvider client={client}>
      <MemoryRouter>{component}</MemoryRouter>
    </QueryClientProvider>,
  )
}
afterEach(() => {
  cleanup()
  vi.unstubAllGlobals()
  vi.restoreAllMocks()
})

function healthStatus(simulated: boolean) {
  const client = new QueryClient({
    defaultOptions: { queries: { retry: false, retryDelay: 0 } },
  })
  return renderHook(() => useHealth(simulated), {
    wrapper: ({ children }) => (
      <QueryClientProvider client={client}>{children}</QueryClientProvider>
    ),
  })
}

it('recovers simulator health after a transient request failure', async () => {
  const fetch = vi
    .fn(() => json({ status: 'ok', simulated: true }))
    .mockRejectedValueOnce(new Error())
  vi.stubGlobal('fetch', fetch)
  const { result } = healthStatus(true)
  expect(result.current.checking).toBe(true)
  await waitFor(() => expect(result.current.connected).toBe(true))
  expect(fetch).toHaveBeenCalledTimes(2)
  expect(fetch).toHaveBeenLastCalledWith('/health', expect.anything())
})

it.each([
  [true, { status: 'ok', simulated: true }, true],
  [true, { status: 'ok' }, false],
  [true, { status: 'unavailable', simulated: true }, false],
  [false, { status: 'ok' }, true],
] as const)('checks health in simulated=%s with %j', async (simulated, body, connected) => {
  vi.stubGlobal('fetch', () => json(body))
  const { result } = healthStatus(simulated)
  await waitFor(() => expect(result.current.checking).toBe(false))
  expect(result.current.connected).toBe(connected)
})

it.each([true, false])(
  'treats 503 as a database outage only in local live mode (%s)',
  async (simulated) => {
    vi.stubGlobal('fetch', async () => new Response(null, { status: 503 }))
    const { result } = healthStatus(simulated)
    await waitFor(() => expect(result.current.checking).toBe(false))
    expect(result.current.connected).toBe(false)
    expect(result.current.apiOnline).toBe(!simulated)
  },
)

it('creates a demo session with a same-origin header only in simulation', async () => {
  const fetch = vi.fn((url: string, options: RequestInit) =>
    json({ mode: url === '/mode' ? 'public-demo' : undefined, method: options.method }),
  )
  vi.stubGlobal('fetch', fetch)
  await initialize()
  expect(fetch.mock.calls[1]).toEqual([
    '/session',
    expect.objectContaining({
      method: 'POST',
      headers: expect.objectContaining({ 'X-NetOpsAI': 'dashboard' }),
    }),
  ])
  fetch.mockClear()
  fetch.mockImplementation(() => json({ mode: 'local', discovery: false }))
  await initialize()
  expect(fetch.mock.calls).toHaveLength(1)
})

it('shows simulated consent and leaves device tools disabled by default', () => {
  mount(
    <Environment.Provider value={{ mode: 'public-demo', discovery: false }}>
      <Conversation devices={devices} />
    </Environment.Provider>,
  )
  const consent = screen.getByRole('checkbox', { name: /simulated/ }) as HTMLInputElement
  expect(consent.checked).toBe(false)
  expect(consent.disabled).toBe(true)
})

it('reads discovery only on demand and waits for import approval', async () => {
  const fetch = vi.fn((url: string, options: RequestInit) => {
    if (url === '/discovery') {
      return json({
        interfaces: [],
        neighbors: [{ name: 'lab', address: '192.168.1.12', mac: 'example' }],
      })
    }
    return json({ devices, method: options.method })
  })
  vi.stubGlobal('fetch', fetch)
  HTMLDialogElement.prototype.showModal = function () {
    this.open = true
  }
  HTMLDialogElement.prototype.close = function () {
    this.open = false
  }
  mount(<Discovery />)
  await screen.findByText(/node1/)
  expect(fetch.mock.calls.map(([url]) => url)).toEqual(['/overview?hours=24'])
  fireEvent.click(screen.getByText('Read local tables'))
  fireEvent.click(await screen.findByText('Review import'))
  expect(fetch.mock.calls).toHaveLength(2)
  fireEvent.click(screen.getByText('Approve and import'))
  await waitFor(() => expect(fetch.mock.calls[2]?.[0]).toBe('/discovery/import'))
  expect(JSON.parse(String(fetch.mock.calls[2][1].body))).toEqual({
    address: '192.168.1.12',
    approved: true,
    platform: 'linux',
  })
})
it('searches inventory without inventing reachability or running checks', async () => {
  const fetch = vi.fn(() => json({ devices }))
  vi.stubGlobal('fetch', fetch)
  mount(<Devices />)
  const search = await screen.findByRole('searchbox')
  fireEvent.change(search, { target: { value: 'NODE2' } })
  expect(screen.queryByText('node1')).toBeNull()
  expect(screen.getByText('Unknown')).toBeTruthy()
  expect(fetch).toHaveBeenCalledTimes(1)
})
it('only submits the selected device path and server-supported SSH command', async () => {
  const fetch = vi.fn(() => json({ run_id: 8 }))
  vi.stubGlobal('fetch', fetch)
  HTMLDialogElement.prototype.showModal = function () {
    this.open = true
  }
  HTMLDialogElement.prototype.close = function () {
    this.open = false
  }
  mount(<RunButton devices={devices} />)
  fireEvent.click(screen.getByText('Run diagnostic'))
  fireEvent.change(screen.getByLabelText('Device'), { target: { value: 'node2' } })
  expect((screen.getByText('ICMP') as HTMLButtonElement).disabled).toBe(true)
  fireEvent.click(screen.getByText('SSH'))
  expect(screen.queryByText('Routing table')).toBeNull()
  fireEvent.change(screen.getByLabelText('SSH diagnostic'), { target: { value: 'interfaces' } })
  expect(fetch).not.toHaveBeenCalled()
  fireEvent.click(screen.getByText('Run SSH check'))
  await waitFor(() =>
    expect(fetch).toHaveBeenCalledWith(
      '/devices/node2/diagnostics',
      expect.objectContaining({
        method: 'POST',
        body: JSON.stringify({ diagnostic_type: 'ssh', command: 'interfaces' }),
      }),
    ),
  )
})
it('paginates with the selected filters and resets the page on filter change', async () => {
  const fetch = vi.fn((url: string) =>
    url.startsWith('/overview')
      ? json({ devices })
      : json(
          Array.from({ length: 11 }, (_, i) => ({
            run_id: i + 1,
            device_id: 'node1',
            diagnostic_type: 'tcp',
            status: 'success',
            completed_at: device.created_at,
          })),
        ),
  )
  vi.stubGlobal('fetch', fetch)
  mount(<Diagnostics />)
  await screen.findByText('#10')
  fireEvent.click(screen.getByText('Next'))
  await waitFor(() =>
    expect(fetch.mock.calls.some(([url]) => url.includes('offset=10'))).toBe(true),
  )
  fireEvent.change(screen.getByLabelText('Check type'), { target: { value: 'icmp' } })
  await waitFor(() =>
    expect(fetch.mock.calls.at(-1)?.[0]).toBe(
      '/diagnostics?limit=11&offset=0&diagnostic_type=icmp',
    ),
  )
})
it('requires an explicit action before requesting potentially provider-assisted analysis', async () => {
  const fetch = vi.fn((url: string) =>
    url.startsWith('/overview')
      ? json({ devices, provider_enabled: false })
      : json({
          source: 'deterministic',
          summary: 'Insufficient recent evidence.',
          severity: 'unknown',
          confidence: 'low',
          evidence: [],
          possible_root_causes: [],
          recommended_steps: [],
          missing_information: ['No diagnostics yet.'],
        }),
  )
  vi.stubGlobal('fetch', fetch)
  mount(<Analysis />)
  await screen.findByText('Offline mode')
  expect(fetch).toHaveBeenCalledTimes(1)
  fireEvent.click(screen.getByRole('button', { name: 'Analyze device' }))
  await screen.findByText('No diagnostics yet.')
  expect(fetch.mock.calls.at(-1)?.[0]).toBe('/devices/node1/analysis')
})
it('defaults chat to read-only, resets consent on edits, target changes and send', async () => {
  const fetch = vi.fn((_url: string, init: RequestInit) =>
    json({
      source: 'deterministic',
      answer: '<script>untrusted</script>',
      citations: [{ id: 'x', title: 'Citation', reference: 'javascript:alert(1)' }],
      recommendations: [],
      limitations: [],
      executed_tools: [],
      evidence: [],
      echo: init.method,
    }),
  )
  vi.stubGlobal('fetch', fetch)
  mount(<Conversation devices={devices} />)
  const box = screen.getByRole('checkbox') as HTMLInputElement
  const choose = (value: string) =>
    fireEvent.change(screen.getByLabelText('Device'), { target: { value } })
  const ask = (value: string) =>
    fireEvent.change(screen.getByLabelText('Question'), { target: { value } })
  const send = () => fireEvent.click(screen.getByLabelText('Send question'))
  expect(box.disabled).toBe(true)
  choose('node1')
  ask('Check TCP')
  send()
  await screen.findByText('<script>untrusted</script>')
  expect(screen.queryByRole('link')).toBeNull()
  expect(JSON.parse(String(fetch.mock.calls[0][1].body)).allow_live_diagnostics).toBe(false)
  ask('Check TCP')
  fireEvent.click(box)
  choose('node2')
  expect(box.checked).toBe(false)
  fireEvent.click(box)
  ask('Run SSH uptime')
  expect(box.checked).toBe(false)
  fireEvent.click(box)
  send()
  await waitFor(() => expect(fetch).toHaveBeenCalledTimes(2))
  expect(JSON.parse(String(fetch.mock.calls[1][1].body))).toEqual({
    device_id: 'node2',
    question: 'Run SSH uptime',
    allow_live_diagnostics: true,
  })
  expect(box.checked).toBe(false)
})
it('limits citation navigation to reviewed HTTPS destinations', () => {
  for (const invalid of [
    'https://github.com/unknown',
    'https://evil.example',
    'https://user@www.rfc-editor.org/rfc/rfc792',
    'javascript:alert(1)',
    '//www.rfc-editor.org/rfc/rfc792',
    'https://www.rfc-editor.org.evil.example/rfc/rfc792',
  ])
    expect(citationUrl(invalid)).toBeUndefined()
  const url = 'https://www.rfc-editor.org/rfc/rfc792'
  expect(citationUrl(url)).toBe(url)
})
it('shows typed rows and excludes raw historical data', () => {
  mount(
    <Result
      result={{
        stdout: 'sensitive',
        interfaces: [{ name: 'eth1', oper_status: 'up' }],
        routes: [{ interface: 'eth1', destination: '0.0.0.0/0' }],
      }}
    />,
  )
  expect(screen.getAllByRole('table')).toHaveLength(2)
  expect(screen.getByText('0.0.0.0/0')).toBeTruthy()
  expect(screen.queryByText('sensitive')).toBeNull()
})
it('shows sanitized errors when the API is unavailable', async () => {
  vi.stubGlobal(
    'fetch',
    vi.fn(() => Promise.resolve(new Response('internal details', { status: 503 }))),
  )
  mount(<Devices />)
  expect((await screen.findByRole('alert')).textContent).toContain('Database unavailable')
  expect(screen.queryByText('internal details')).toBeNull()
})
