import { useState } from 'react'
import {
  Area,
  AreaChart,
  CartesianGrid,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from 'recharts'
import { clock, date, type Summary } from './api'
import { Empty, Panel } from './common'

const metrics = ['TCP latency', 'ICMP RTT', 'Packet loss'] as const
export function Performance({ samples }: { samples: Summary['samples'] }) {
  const series = metrics.map((_, i) =>
    samples
      .filter((s) => s.diagnostic_type === (i === 0 ? 'tcp' : 'icmp'))
      .map((s) => ({ ...s, value: i === 2 ? s.loss_percent : s.latency_ms }))
      .filter((s) => s.value !== null),
  )
  const [choice, setChoice] = useState<number>()
  const selected =
    choice ??
    Math.max(
      0,
      series.findIndex((s) => s.length > 0),
    )
  const rows = series[selected]
  const unit = selected === 2 ? '%' : ' ms'
  const color = selected === 2 ? '#ffad65' : 'var(--color-primary)'
  const avg = rows.reduce((a, b) => a + (b.value ?? 0), 0) / rows.length
  return (
    <Panel
      title="Network performance"
      className="performance"
      action={
        <select
          aria-label="Chart metric"
          value={selected}
          onChange={(e) => setChoice(Number(e.target.value))}
        >
          {metrics.map((m, i) => (
            <option key={m} value={i}>
              {m}
            </option>
          ))}
        </select>
      }
    >
      {rows.length ? (
        <>
          <div className="chart-key">
            <span>
              <i style={{ background: color }} />
              {metrics[selected]}
            </span>
            <span>
              Avg{' '}
              <b>
                {Number(avg.toFixed(2))}
                {unit}
              </b>
            </span>
            <span>{rows.length} samples</span>
          </div>
          <div
            className="chart"
            role="img"
            aria-label={metrics[selected] + ' by run, average ' + avg.toFixed(2) + unit}
          >
            <ResponsiveContainer width="100%" height="100%" minWidth={0}>
              <AreaChart data={rows} margin={{ left: 0, right: 26, top: 8, bottom: 0 }}>
                <defs>
                  <linearGradient id="area" x1="0" y1="0" x2="0" y2="1">
                    <stop offset="0%" stopColor={color} stopOpacity={0.23} />
                    <stop offset="100%" stopColor={color} stopOpacity={0.01} />
                  </linearGradient>
                </defs>
                <CartesianGrid strokeDasharray="3 4" vertical={false} stroke="#303539" />
                <XAxis
                  dataKey="run_id"
                  tickFormatter={(id) => {
                    const sample = rows.find((r) => r.run_id === Number(id))
                    return sample ? clock(sample.completed_at) : ''
                  }}
                  minTickGap={35}
                  tickLine={false}
                  axisLine={false}
                  tickMargin={10}
                  height={34}
                />
                <YAxis
                  width={62}
                  tickFormatter={(v) => Number(v.toFixed(2)) + unit}
                  tickLine={false}
                  axisLine={false}
                  domain={selected === 2 ? [0, 100] : [0, 'auto']}
                />
                <Tooltip
                  content={({ active, payload }) => {
                    const point = payload?.[0]?.payload
                    return active && point ? (
                      <div className="tip">
                        <b>
                          {point.device_id} · #{point.run_id}
                        </b>
                        <p>
                          {date(point.completed_at)} {clock(point.completed_at)}
                        </p>
                        {Number(point.value.toFixed(2))}
                        {unit}
                      </div>
                    ) : null
                  }}
                />
                <Area
                  type="linear"
                  dataKey="value"
                  isAnimationActive={false}
                  stroke={color}
                  fill="url(#area)"
                  strokeWidth={2}
                  dot={rows.length < 26 ? { r: 3, fill: color, stroke: '#16191c' } : false}
                />
              </AreaChart>
            </ResponsiveContainer>
          </div>
        </>
      ) : (
        <Empty>No {metrics[selected]} samples in this window.</Empty>
      )}
    </Panel>
  )
}
