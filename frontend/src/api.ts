import { useQuery, useQueryClient } from '@tanstack/react-query'
import { createContext, useContext } from 'react'
import type { components } from './schema'
type S = components['schemas']
export const localSimulation = /^\/dashboard\/simulation(?:\/|$)/.test(window.location.pathname)
export type Mode = { mode: 'local' | 'public-demo' | 'local-simulation'; discovery: boolean }
export const Environment = createContext<Mode>({ mode: 'local', discovery: false })
export const useSimulated = () => useContext(Environment).mode !== 'local'
export async function initialize(): Promise<Mode> {
  const info = await api<Mode>('/mode')
  if (info.mode !== 'local') await api('/session', {})
  return info
}
export type Device = S['InventoryItem']
export type Summary = S['Overview']
export type Run = S['RunRead']
export type Report = S['Analysis']
export type Chat = S['ChatResponse']
export type Diagnostic = S['DiagnosticRequest']
export type Message = S['ChatRequest']
export type Kind = Diagnostic['diagnostic_type']
export const devicePath = (id: string) => '/devices/' + encodeURIComponent(id)
export class ApiError extends Error {
  constructor(public status: number) {
    super(
      (
        {
          401: 'Lab session expired. Reload this page for a fresh session.',
          403: 'Request denied. Check the origin or device approval.',
          404: 'Record or device not found.',
          422: 'Check the input and supported diagnostics.',
          429: 'Capacity reached. Try again shortly.',
          503: 'Database unavailable.',
          504: 'Time budget exceeded. Check history before retrying.',
        } as Record<number, string>
      )[status] ?? 'Request failed. Check the local API and try again.',
    )
  }
}
export async function api<T>(
  url: string,
  body?: object | null,
  method: 'POST' | 'PUT' = 'POST',
): Promise<T> {
  let res: Response
  try {
    res = await fetch((localSimulation ? '/simulation' : '') + url, {
      signal: AbortSignal.timeout(45000),
      redirect: 'error',
      headers: {
        'X-NetOpsAI': 'dashboard',
        ...(body !== undefined ? { 'Content-Type': 'application/json' } : {}),
      },
      ...(body !== undefined
        ? {
            method,
            body: body === null ? undefined : JSON.stringify(body),
          }
        : {}),
    })
  } catch {
    throw new ApiError(0)
  }
  if (!res.ok) throw new ApiError(res.status)
  return res.json()
}
export function useHealth(simulated: boolean) {
  const health = useQuery({
    queryKey: ['health', simulated],
    queryFn: () => api<{ status: string; simulated?: boolean }>('/health'),
    retry: 1,
    refetchInterval: 30000,
    refetchOnWindowFocus: true,
  })
  const connected =
    health.isSuccess &&
    health.data?.status === 'ok' &&
    (!simulated || health.data.simulated === true)
  // Only the local API reports a database failure via HTTP 503.
  const apiOnline =
    connected || (!simulated && health.error instanceof ApiError && health.error.status === 503)
  return { checking: health.isPending, connected, apiOnline }
}
export function useOverview(hours = 24, id = '') {
  return useQuery({
    queryKey: ['overview', hours, id],
    queryFn: () =>
      api<Summary>('/overview?hours=' + hours + (id ? '&device_id=' + encodeURIComponent(id) : '')),
    refetchInterval: 30000,
  })
}
export function useRefresh() {
  const client = useQueryClient()
  return () => client.invalidateQueries()
}
export function historyUrl(limit: number, offset = 0, device = '', kind = '', outcome = '') {
  const params = new URLSearchParams({ limit: String(limit), offset: String(offset) })
  if (device) params.set('device_id', device)
  if (kind) params.set('diagnostic_type', kind)
  if (outcome) params.set('outcome', outcome)
  return '/diagnostics?' + params
}
export function useRuns(url: string) {
  return useQuery({
    queryKey: ['runs', url],
    queryFn: () => api<Run[]>(url),
    refetchInterval: 30000,
  })
}
export const platforms = { linux: 'Linux', sonic: 'SONiC', cisco_ios: 'Cisco IOS' }
export function label(s: string) {
  return s.replaceAll('_', ' ').replace(/^./, (x) => x.toUpperCase())
}
export function clock(time: string) {
  return new Date(time).toLocaleTimeString('en-GB', { hour12: false })
}
export function date(time: string) {
  return new Date(time).toLocaleDateString('en-GB', { month: 'short', day: 'numeric' })
}
export const kinds: Kind[] = ['tcp', 'dns', 'icmp', 'ssh']
