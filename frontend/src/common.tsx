import { useEffect, useRef, type ReactNode } from 'react'
import { ArrowLeft, ChevronRight, CircleAlert, Database, X } from 'lucide-react'
import { Link } from 'react-router-dom'
import { Button } from './components/ui/button'
import { clock, date, devicePath, label, type Device, type Run } from './api'
export { Button }
export function Title({
  title,
  description,
  children,
}: {
  title: string
  description: string
  children?: ReactNode
}) {
  return (
    <div className="title">
      <div>
        <h1>{title}</h1>
        <p>{description}</p>
      </div>
      <div className="actions">{children}</div>
    </div>
  )
}
export function Panel({
  title,
  action,
  children,
  className = '',
}: {
  title: string
  action?: ReactNode
  children: ReactNode
  className?: string
}) {
  return (
    <section className={'panel ' + className}>
      <div className="panel-title">
        <h2>{title}</h2>
        {action}
      </div>
      {children}
    </section>
  )
}
export function Empty({ children }: { children: ReactNode }) {
  return (
    <div className="empty">
      <Database size={21} />
      {children}
    </div>
  )
}
export function Loading() {
  return <div role="status" aria-label="Loading" className="skeleton" />
}
export function ErrorBox({ error, retry }: { error: Error; retry?: () => void }) {
  return (
    <div className="error" role="alert">
      <CircleAlert size={17} />
      {error.message}
      {retry && (
        <Button size="sm" variant="outline" onClick={() => retry()}>
          Retry
        </Button>
      )}
    </div>
  )
}
export function Badge({ value }: { value: string }) {
  const tone = ['reachable', 'success', 'info', 'up'].includes(value)
    ? 'good'
    : ['unconfirmed', 'warning', 'partial_loss', 'low'].includes(value)
      ? 'warn'
      : ['unknown', 'unregistered', 'medium', 'offline', 'deterministic'].includes(value)
        ? 'neutral'
        : 'bad'
  return (
    <span className={'badge ' + tone}>
      <i />
      {label(value)}
    </span>
  )
}
export function Back({ to, children }: { to: string; children: ReactNode }) {
  return (
    <Link className="back" to={to}>
      <ArrowLeft size={15} />
      {children}
    </Link>
  )
}
export function RunLink({ id }: { id: number }) {
  return (
    <Link className="accent mono" to={'/diagnostics/' + id}>
      #{id}
    </Link>
  )
}
export function DeviceSelect({
  devices,
  value,
  onChange,
  placeholder,
}: {
  devices: Device[]
  value: string
  onChange: (id: string) => void
  placeholder?: string
}) {
  return (
    <select aria-label="Device" value={value} onChange={(e) => onChange(e.target.value)}>
      {placeholder && <option value="">{placeholder}</option>}
      {devices.map((d) => (
        <option key={d.device_id} value={d.device_id}>
          {d.device_id}
        </option>
      ))}
    </select>
  )
}
export function RunTable({ runs }: { runs: Run[] }) {
  if (!runs.length) return <Empty>No diagnostic records to display.</Empty>
  return (
    <div className="scroll">
      <table>
        <thead>
          <tr>
            <th>Run</th>
            <th>Device</th>
            <th>Check</th>
            <th>Outcome</th>
            <th>Completed</th>
            <th aria-label="Details" />
          </tr>
        </thead>
        <tbody>
          {runs.map((r) => (
            <tr key={r.run_id}>
              <td>
                <RunLink id={r.run_id} />
              </td>
              <td>
                <Link to={devicePath(r.device_id)}>{r.device_id}</Link>
              </td>
              <td>
                <span className="mono">{r.diagnostic_type.toUpperCase()}</span>
              </td>
              <td>
                <Badge value={r.status} />
              </td>
              <td className="muted">
                {date(r.completed_at)} · {clock(r.completed_at)}
              </td>
              <td>
                <Link aria-label={'View run ' + r.run_id} to={'/diagnostics/' + r.run_id}>
                  <ChevronRight size={16} />
                </Link>
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  )
}
export function Dialog({
  title,
  onClose,
  children,
}: {
  title: string
  onClose: () => void
  children: ReactNode
}) {
  const ref = useRef<HTMLDialogElement>(null)
  useEffect(() => {
    const el = ref.current!
    el.showModal()
    return () => el.close()
  }, [])
  return (
    <dialog ref={ref} onCancel={onClose} aria-label={title}>
      <div className="flex items-center justify-between">
        <h2>{title}</h2>
        <Button variant="ghost" size="icon" aria-label="Close" onClick={onClose}>
          <X />
        </Button>
      </div>
      {children}
    </dialog>
  )
}
