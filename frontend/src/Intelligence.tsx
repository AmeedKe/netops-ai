import { useEffect, useRef, useState } from 'react'
import { useMutation } from '@tanstack/react-query'
import { useSearchParams } from 'react-router-dom'
import { ArrowUp, BrainCircuit, ExternalLink, MessagesSquare, ShieldCheck } from 'lucide-react'
import {
  api,
  useSimulated,
  devicePath,
  label,
  useOverview,
  useRefresh,
  type Chat,
  type Device,
  type Message,
  type Report,
} from './api'
import {
  Badge,
  Button,
  DeviceSelect,
  Empty,
  ErrorBox,
  Loading,
  Panel,
  RunLink,
  Title,
} from './common'
function Source({ mode }: { mode: Chat['source'] }) {
  return (
    <span className="source">
      <ShieldCheck size={15} />
      {mode === 'deterministic' ? 'Deterministic' : 'LLM-assisted'}
    </span>
  )
}
function Mode({ enabled }: { enabled: boolean }) {
  return (
    <span className="source">
      <i />
      {enabled ? 'Provider enabled' : 'Offline mode'}
    </span>
  )
}
function Notes({ title, items }: { title: string; items: string[] }) {
  return items.length ? (
    <div className="notes">
      <h3>{title}</h3>
      <ul>
        {items.map((v, i) => (
          <li key={i}>{v}</li>
        ))}
      </ul>
    </div>
  ) : null
}
function Evidence({ facts }: { facts: Report['evidence'] }) {
  return facts.length ? (
    <div className="notes">
      <h3>Supporting evidence</h3>
      {facts.map((f) => (
        <p key={f.run_id}>
          <RunLink id={f.run_id} /> {f.observation}
        </p>
      ))}
    </div>
  ) : (
    <p>No recent diagnostic evidence.</p>
  )
}
export function Analysis() {
  const q = useOverview()
  const [params] = useSearchParams()
  if (q.error) return <ErrorBox error={q.error} retry={q.refetch} />
  if (!q.data) return <Loading />
  const devices = q.data.devices
  return (
    <>
      <Title
        title="Root cause analysis"
        description="Interpret the latest 20 checks from the past 15 minutes without running new diagnostics."
      >
        <Mode enabled={q.data.provider_enabled} />
      </Title>
      {devices.length ? (
        <Analyze
          devices={devices}
          initial={
            devices.find((d) => d.device_id === params.get('device'))?.device_id ??
            devices[0].device_id
          }
        />
      ) : (
        <Empty>Register a device to analyze its history.</Empty>
      )}
    </>
  )
}
function Analyze({ devices, initial }: { devices: Device[]; initial: string }) {
  const [id, setId] = useState(initial)
  const q = useMutation({ mutationFn: () => api<Report>(devicePath(id) + '/analysis', null) })
  const d = q.data
  return (
    <>
      <div className="actions">
        <DeviceSelect
          devices={devices}
          value={id}
          onChange={(v) => {
            q.reset()
            setId(v)
          }}
        />
        <Button disabled={q.isPending} onClick={() => q.mutate()}>
          <BrainCircuit />
          {q.isPending ? 'Analyzing…' : 'Analyze device'}
        </Button>
      </div>
      {q.error ? (
        <ErrorBox error={q.error} />
      ) : q.isPending ? (
        <Loading />
      ) : !d ? (
        <Panel title="Analysis">
          <Empty>Select a registered device and choose Analyze device.</Empty>
        </Panel>
      ) : (
        <>
          <Panel title="Summary" action={<Source mode={d.source} />}>
            <div className="padded stack">
              <div className="actions">
                Severity <Badge value={d.severity} /> Confidence <b>{label(d.confidence)}</b>
              </div>
              <div className="lead">{d.summary}</div>
            </div>
          </Panel>
          <div className="split">
            <Panel title="Possible root causes">
              <div className="stack padded">
                {!d.possible_root_causes.length && <p>No supported hypothesis.</p>}
                {d.possible_root_causes.map((c, i) => (
                  <div key={i} className="stack hypothesis">
                    <b>{c.cause}</b>
                    <div className="actions">
                      <Badge value={c.severity} />
                      {label(c.confidence)} confidence{' '}
                      {c.evidence_ids.map((id) => (
                        <RunLink key={id} id={id} />
                      ))}
                    </div>
                    <p>{c.recommended_step}</p>
                  </div>
                ))}
                <Evidence facts={d.evidence} />
              </div>
            </Panel>
            <Panel title="Next steps">
              <div className="padded stack">
                {!d.recommended_steps.length && !d.missing_information.length && (
                  <p>No further steps suggested.</p>
                )}
                <Notes title="Recommendations" items={d.recommended_steps} />
                <Notes title="Missing information" items={d.missing_information} />
              </div>
            </Panel>
          </div>
        </>
      )}
    </>
  )
}
export function citationUrl(ref: string) {
  try {
    const u = new URL(ref)
    if (u.protocol !== 'https:' || u.username || u.password || u.port || u.search || u.hash) return
    if (u.hostname === 'www.rfc-editor.org' && /^\/rfc\/rfc\d+$/.test(u.pathname)) return u.href
    if (
      u.hostname === 'github.com' &&
      [
        '/sonic-net/SONiC/wiki/Architecture',
        '/sonic-net/SONiC/wiki/Troubleshooting-Guide',
      ].includes(u.pathname)
    )
      return u.href
    if (u.href === 'https://containerlab.dev/manual/kinds/sonic-vs/') return u.href
  } catch {
    return
  }
}
function Reply({ data }: { data: Chat }) {
  return (
    <div className="answer stack">
      <div className="actions">
        <b>NetOpsAI</b>
        <Source mode={data.source} />
      </div>
      <div className="lead">{data.answer}</div>
      {data.evidence.length > 0 && <Evidence facts={data.evidence} />}
      <Notes title="Recommendations" items={data.recommendations} />
      <Notes title="Limitations" items={data.limitations} />
      {data.citations.length > 0 && (
        <div className="actions">
          {data.citations.map((c) => {
            const url = citationUrl(c.reference)
            return url ? (
              <a className="chip" key={c.id} href={url} target="_blank" rel="noopener noreferrer">
                [{c.id}] {c.title}
                <ExternalLink size={13} />
              </a>
            ) : (
              <span className="chip" key={c.id}>
                [{c.id}] {c.title} · {c.reference}
              </span>
            )
          })}
        </div>
      )}
      <details>
        <summary>Executed tools ({data.executed_tools.length})</summary>
        {data.executed_tools.map((t, i) => (
          <p key={i}>
            {label(t.name)} · {label(t.outcome)} {t.run_id && <RunLink id={t.run_id} />}
          </p>
        ))}
      </details>
    </div>
  )
}
export function Assistant() {
  const q = useOverview()
  if (q.error) return <ErrorBox error={q.error} retry={q.refetch} />
  if (!q.data) return <Loading />
  return (
    <>
      <Title
        title="AI assistant"
        description="Ask about network symptoms, lab procedures or a device’s recent checks."
      >
        <Mode enabled={q.data.provider_enabled} />
      </Title>
      <Conversation devices={q.data.devices} />
    </>
  )
}
type Turn = { request: Message; reply?: Chat; error?: Error }
export function Conversation({ devices }: { devices: Device[] }) {
  const simulated = useSimulated()
  const [id, setId] = useState('')
  const [question, setQuestion] = useState('')
  const [live, setLive] = useState(false)
  const [turns, setTurns] = useState<Turn[]>([])
  const refresh = useRefresh()
  const end = useRef<HTMLDivElement>(null)
  const chat = useMutation({
    mutationFn: (body: Message) => api<Chat>('/assistant/chat', body),
    onSettled: (reply, error, request) => {
      setTurns((prev) => [...prev.slice(-19), { request, reply, error: error ?? undefined }])
      if (request.allow_live_diagnostics) void refresh()
    },
  })
  useEffect(() => {
    if (turns.length || chat.isPending) end.current?.scrollIntoView?.({ block: 'nearest' })
  }, [turns, chat.isPending])
  const send = () => {
    if (chat.isPending || !question.trim()) return
    chat.mutate({
      question: question.trim(),
      device_id: id || null,
      allow_live_diagnostics: !!id && live,
    })
    setLive(false)
    setQuestion('')
  }
  return (
    <section className="panel conversation">
      <div className="chatbar">
        <DeviceSelect
          devices={devices}
          value={id}
          placeholder="General guidance"
          onChange={(v) => {
            setId(v)
            setLive(false)
          }}
        />
        <Button
          variant="ghost"
          size="sm"
          disabled={!turns.length || chat.isPending}
          onClick={() => {
            setTurns([])
            setLive(false)
            setQuestion('')
            chat.reset()
          }}
        >
          Clear chat
        </Button>
      </div>
      <div role="log" className="thread">
        {!turns.length && !chat.isPending && (
          <div className="welcome">
            <MessagesSquare size={34} />
            <h2>What would you like to troubleshoot?</h2>
            <p>Each question uses the selected device and local guide independently.</p>
            <div className="actions justify-center">
              {[
                'Why is TCP refusing connections?',
                'How does SONiC VS port mapping work?',
                'Why did SSH host key verification fail?',
              ].map((t) => (
                <button
                  key={t}
                  className="chip"
                  onClick={() => {
                    setQuestion(t)
                    setLive(false)
                  }}
                >
                  {t}
                </button>
              ))}
            </div>
          </div>
        )}
        {[...turns, ...(chat.isPending ? [{ request: chat.variables } as Turn] : [])].map(
          (t, i) => (
            <div key={i} className="turn">
              <div className="bubble">
                <small>
                  {t.request.device_id ?? 'General guidance'} ·{' '}
                  {t.request.allow_live_diagnostics
                    ? simulated
                      ? 'Simulation allowed'
                      : 'Live check allowed'
                    : 'History only'}
                </small>
                {t.request.question}
              </div>
              {t.reply ? (
                <Reply data={t.reply} />
              ) : t.error ? (
                <ErrorBox error={t.error} />
              ) : (
                <Loading />
              )}
            </div>
          ),
        )}
        <div ref={end} />
      </div>
      <form
        className="compose"
        onSubmit={(e) => {
          e.preventDefault()
          send()
        }}
      >
        <div className="input-line">
          <textarea
            rows={2}
            aria-label="Question"
            maxLength={512}
            placeholder="Ask a troubleshooting question…"
            value={question}
            onKeyDown={(e) => {
              if (e.key === 'Enter' && !e.shiftKey && !e.nativeEvent.isComposing) {
                e.preventDefault()
                send()
              }
            }}
            onChange={(e) => {
              setQuestion(e.target.value)
              setLive(false)
            }}
          />
          <Button
            type="submit"
            size="icon"
            aria-label="Send question"
            disabled={!question.trim() || chat.isPending}
          >
            <ArrowUp />
          </Button>
        </div>
        <div className="actions">
          <label>
            <input
              type="checkbox"
              checked={live}
              disabled={!id || !question.trim() || chat.isPending}
              onChange={(e) => setLive(e.target.checked)}
            />{' '}
            Allow one {simulated ? 'simulated' : 'live'} diagnostic
          </label>
          <small>
            {live ? 'Only for this question' : simulated ? 'History only' : 'Live checks off'} ·
            Keep credentials out of chat
          </small>
        </div>
      </form>
    </section>
  )
}
