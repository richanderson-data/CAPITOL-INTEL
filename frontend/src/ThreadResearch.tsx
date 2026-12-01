import { useEffect, useRef, useState, type FormEvent } from 'react'
import { request } from './argusShared'
import { threadCaseLink } from './ThreadDiscovery'

export type Transfer = { note: string; filing: string; row: number; group?: string; year?: number; topic?: string; priorCase?: string; eventId?:string;asOf?:string }
type Framework = 'hypotheses' | 'chronology' | 'companies'
type Run = {
  id: string; topic: string; status: 'queued' | 'running' | 'completed' | 'failed'
  stage: string; board_id: string | null; error: string | null
}

const frameworks = { hypotheses: 'Competing hypotheses', chronology: 'Chronology and gaps', companies: 'Company records and affiliations' } as const

export function ThreadResearch({ transfer }: { transfer: Transfer }) {
  const [runs, setRuns] = useState<Run[]>([])
  const [runId, setRunId] = useState('')
  const [topic, setTopic] = useState(transfer.topic ?? '')
  const [framework, setFramework] = useState<Framework>('hypotheses')
  const [online, setOnline] = useState(true)
  const [queueing, setQueueing] = useState(false)
  const [error, setError] = useState('')
  const [launch, setLaunch] = useState<Run | null>(null)
  const requestId = useRef('')
  const autoOpen = useRef('')
  const topicTouched = useRef(false)
  const running = launch?.status === 'queued' || launch?.status === 'running'

  useEffect(() => {
    const controller = new AbortController()
    const options = { signal: controller.signal }
    function onError(failure: unknown) {
      if (!controller.signal.aborted) setError((failure as Error).message)
    }

    request<Run[]>('/api/thread/research', options).then(setRuns).catch(onError)
    if(transfer.eventId){
      request<{selected:{member_name:string;asset_name:string}|null}>(`/api/events/${encodeURIComponent(transfer.eventId)}/versions?as_of=${encodeURIComponent(transfer.asOf??'2025-12-31')}`,options).then(value=>{if(!value.selected){setError('This event was not available at the selected disclosure cutoff.');return}if(!topicTouched.current)setTopic(`What do the disclosed records show about ${value.selected.member_name} and ${value.selected.asset_name} as of ${transfer.asOf??'2025-12-31'}?`.slice(0,420))}).catch(onError)
    } else if (transfer.note) {
      request<{ question: string }>(`/api/argus/log/${transfer.note}`, options)
        .then(note => { if (!topicTouched.current) setTopic(note.question.slice(0, 420)) }).catch(onError)
    } else if (transfer.filing) {
      request<{ filing_id: string; row_number: number; asset_name: string; member_name: string }[]>(
        `/api/transactions?search=${transfer.filing}`, options,
      ).then(rows => {
        const row = rows.find(item => item.filing_id === transfer.filing && item.row_number === transfer.row)
        if (row && !topicTouched.current) setTopic(`What does the record show about ${row.member_name.replace(/^Hon\. /, '')} and ${row.asset_name}?`.slice(0, 420))
      }).catch(onError)
    }
    return () => controller.abort()
  }, [transfer.note, transfer.filing, transfer.row,transfer.eventId,transfer.asOf])

  useEffect(() => {
    if (!runId) return
    const controller = new AbortController()
    let timer: ReturnType<typeof setTimeout> | undefined
    async function poll() {
      try {
        const run = await request<Run>(`/api/thread/research/${runId}`, { signal: controller.signal })
        if (controller.signal.aborted) return
        setLaunch(run)
        setError('')
        setRuns(previous => [run, ...previous.filter(item => item.id !== run.id)])
        if (run.status === 'completed' && run.board_id && autoOpen.current === run.id) {
          autoOpen.current = ''
          window.location.hash = threadCaseLink(run.board_id)
          return
        }
        if (run.status === 'queued' || run.status === 'running') timer = setTimeout(poll, 1400)
      } catch (failure) {
        if (!controller.signal.aborted) {
          setError((failure as Error).message)
          timer = setTimeout(poll, 3500)
        }
      }
    }
    void poll()
    return () => { controller.abort(); clearTimeout(timer) }
  }, [runId])

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (queueing || running || topic.trim().length < 8) return
    setQueueing(true)
    setError('')
    requestId.current ||= crypto.randomUUID()
    try {
      const run = await request<Run>('/api/thread/research', {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ id: requestId.current, topic, framework, online,
          event_id:transfer.eventId||null,event_as_of:transfer.eventId?(transfer.asOf??'2025-12-31'):null,
          note: transfer.note || null, filing: transfer.filing || null, row: transfer.filing ? transfer.row : null,
          group: transfer.group || null, year: transfer.year ?? null, prior_case: transfer.priorCase ?? null }),
      })
      autoOpen.current = run.id
      setLaunch(run)
      setRunId(run.id)
      requestId.current = ''
    } catch (failure) {
      setError((failure as Error).message)
    } finally {
      setQueueing(false)
    }
  }

  return <div className="thread-research-content">
    {launch && <div className="thread-run" role="status">
      <strong>{running ? 'Building the case' : launch.status === 'failed' ? 'Research stopped' : 'Case ready'}</strong>
      <span>{launch.error || (running ? launch.stage : launch.topic)}</span>
      {running && <small>THREAD keeps working if you leave this page.</small>}
      {launch.board_id && <a href={threadCaseLink(launch.board_id)}>Read case →</a>}
    </div>}
    {!running && <form className="thread-research-form" onSubmit={event => void submit(event)}>
      <label>Research question<textarea value={topic} maxLength={420} required rows={2}
        placeholder="What do the public records show?"
        onChange={event => { topicTouched.current = true; setTopic(event.target.value); requestId.current = '' }} /></label>
      {transfer.eventId && <p>Includes the selected reconciled event at the disclosure cutoff {transfer.asOf??'2025-12-31'}. Source indices remain distinct from printed row IDs.</p>}
      {(transfer.note || transfer.filing) && <small>{transfer.note ? 'Includes citations from the selected ARGUS answer.' :
        `Includes House filing #${transfer.filing}, row ${transfer.row}.`}</small>}
      {transfer.group && <small>Includes filings for the selected organization{transfer.year ? ` in ${transfer.year}` : ''}.</small>}
      {transfer.priorCase && <small>Includes key evidence from the <a href={threadCaseLink(transfer.priorCase)}>previous case</a>.</small>}
      <details className="thread-fold">
        <summary>Research options</summary>
        <div className="thread-research-options">
          <label>Research framework<select value={framework} onChange={event => {
            setFramework(event.target.value as Framework); requestId.current = ''
          }}>
            {Object.entries(frameworks).map(([value, text]) => <option key={value} value={value}>{text}</option>)}
          </select></label>
          <label className="thread-online"><input type="checkbox" checked={online}
            onChange={event => { setOnline(event.target.checked); requestId.current = '' }} /> Search public web sources</label>
        </div>
      </details>
      <div><button type="submit" className="thread-primary" disabled={queueing || topic.trim().length < 8}>Build case</button></div>
    </form>}
    {error && <p className="thread-error" role="alert">{error}</p>}
    {runs.length > 0 && <p><a href="#activity">View research activity and history ↗</a></p>}
  </div>
}
