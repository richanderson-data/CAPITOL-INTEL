import { savedAnswerLink } from './savedResearch'
import { useEffect, useRef, useState, type FormEvent } from 'react'
import { ArgusAnswer, type Answer } from './ArgusAnswer'
import { ArgusLog } from './ArgusLog'
import { ArgusResearchJobs } from './ArgusResearchJobs'
import { ArgusWatch } from './ArgusWatch'
import { request } from './argusShared'
import './argus.css'

type ModelList = { models: string[]; default: string | null }
type Exchange = { id: number; question: string; answer?: Answer; error?: string }
const questionLimit = 2000

const examples = [
  'Which stocks were most traded by House members in 2025?',
  'Compare trade activity in 2023 and 2025',
  'Which lawmakers reported the most stock trades in 2025?',
  'What does the STOCK Act require lawmakers to disclose?',
]

export function ArgusAssistant({ mode, onOpen, coverage, focusNote, reviewId = '', initialQuestion = '', savedQuery = '', savedPage = 0 }: {
  mode: 'ask' | 'jobs' | 'log' | 'watch' | null
  onOpen: (filingId: string, row: number) => void
  coverage: { rows: number; imported: number; indexed: number } | null
  reviewId?: string
  savedQuery?: string
  savedPage?: number
  focusNote: string
  initialQuestion?: string
}) {
  const [query, setQuery] = useState('')
  const [models, setModels] = useState<ModelList | null>(null)
  const [model, setModel] = useState('')
  const [modelError, setModelError] = useState('')
  const [loadingModels, setLoadingModels] = useState(false)
  const [modelRefresh, setModelRefresh] = useState(0)
  const [exchanges, setExchanges] = useState<Exchange[]>([])
  const [pending, setPending] = useState<number | null>(null)
  const [useWeb, setUseWeb] = useState(true)
  const [save, setSave] = useState(true)
  const pendingAnswer = useRef<HTMLElement>(null)
  const sequence = useRef(0)
  const busy = useRef(false)

  useEffect(() => {
    if (initialQuestion) {
      setQuery(initialQuestion)
      document.getElementById('argus-question')?.focus()
    }
  }, [initialQuestion])

  useEffect(() => {
    if (mode !== 'ask') return
    const controller = new AbortController()
    setLoadingModels(true)
    setModelError('')
    request<ModelList>('/api/argus/models', { signal: controller.signal }).then(list => {
      setModels(list)
      setModel(current => list.models.includes(current) ? current : list.default ?? '')
    }).catch(error => {
      if (!controller.signal.aborted) {
        setModels(null)
        setModel('')
        setModelError(error.message)
      }
    }).finally(() => {
      if (!controller.signal.aborted) setLoadingModels(false)
    })
    return () => controller.abort()
  }, [mode, modelRefresh])

  useEffect(() => {
    if (pending !== null && mode === 'ask') pendingAnswer.current?.scrollIntoView({ block: 'nearest' })
  }, [pending, mode])

  const ready = pending === null

  async function ask(text: string) {
    const question = text.trim()
    if (!ready || busy.current || question.length < 3 || question.length > questionLimit) return
    busy.current = true
    const id = ++sequence.current
    setPending(id)
    setQuery('')
    setExchanges(previous => [{ id, question }, ...previous].slice(0, 12))
    try {
      const answer = await request<Answer>('/api/argus/ask', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ question, use_web: useWeb, save,
          previous_question: exchanges.find(item => item.answer)?.question,
          time_zone: Intl.DateTimeFormat().resolvedOptions().timeZone,
          ...(model ? { model } : {}) }),
      })
      setExchanges(previous => previous.map(item => item.id === id ? { ...item, answer } : item))
    } catch (error) {
      const message = error instanceof Error ? error.message : 'The research request failed.'
      setExchanges(previous => previous.map(item => item.id === id ? { ...item, error: message } : item))
    } finally {
      busy.current = false
      setPending(null)
    }
  }

  function submit(event: FormEvent) {
    event.preventDefault()
    void ask(query)
  }

  return <section className="argus" aria-labelledby="argus-title" hidden={!mode}>
    <header className="argus-heading">
      <div>
        <h1 id="argus-title">ARGUS <em>Assistant.</em></h1>
        {mode === 'ask' && <p>Ask a question or research markets, government, and public records.</p>}
      </div>
      <div className="argus-model" hidden={mode !== 'ask'} data-connected={Boolean(model && !loadingModels)}>
        <label htmlFor="argus-model">Ollama model</label>
        <select id="argus-model" value={model} onChange={event => setModel(event.target.value)} disabled={!models?.models.length || loadingModels || pending !== null}>
          {!model && <option value="">{loadingModels ? 'Checking Ollama…' : 'No model available'}</option>}
          {models?.models.map(name => <option key={name}>{name}</option>)}
        </select>
        <button type="button" onClick={() => setModelRefresh(value => value + 1)} disabled={loadingModels || pending !== null}>Refresh models</button>
        {(modelError || (models && !models.models.length)) && <p role="status">Local models are unavailable. Archive rankings and public source lookups are still available.</p>}
      </div>
    </header>

    <nav className="argus-nav" aria-label="ARGUS workspace">
      <a href="#argus" aria-current={mode === 'ask' ? 'page' : undefined}>Ask ARGUS</a>
      <a href="#argus-saved" aria-current={mode === 'log' ? 'page' : undefined}>Saved answers</a>
      <a href="#argus-watch" aria-current={mode === 'watch' ? 'page' : undefined}>Keyword watch</a>
    </nav>

    {mode === 'jobs' && <p className="saved-report-navigation"><a href="#activity">← Activity</a> · Saved crypto disclosure report</p>}
    <ArgusResearchJobs key={reviewId} initialJobId={reviewId} visible={mode === 'jobs'} onOpen={onOpen} />
    <ArgusLog searchQuery={savedQuery} pageOffset={savedPage} visible={mode === 'log'} onOpen={onOpen} focusNote={focusNote} />
    <ArgusWatch visible={mode === 'watch'} />
    <div hidden={mode !== 'ask'}>
      <form className="argus-form" onSubmit={submit}>
        <label htmlFor="argus-question">Research question</label>
        <textarea id="argus-question" value={query} onChange={event => setQuery(event.target.value)} rows={2} maxLength={questionLimit}
          placeholder="Ask a question, look up a company, or trace a public record." />
        <div className="argus-form-actions">
          <label title="Send public search terms when the question needs web sources"><input type="checkbox" checked={useWeb} onChange={event => setUseWeb(event.target.checked)} /> Use web sources</label>
          <label><input type="checkbox" checked={save} onChange={event => setSave(event.target.checked)} /> Save sourced answers</label>
          <button type="submit" disabled={!ready || query.trim().length < 3}>Ask ARGUS <span aria-hidden="true">↗</span></button>
        </div>
      </form>

      <div className="argus-examples" aria-label="Example questions">
        {examples.map(example => <button type="button" key={example} disabled={!ready} onClick={() => void ask(example)}>{example}</button>)}
      </div>

      <div className="argus-archive">
        {coverage && <span>{coverage.rows} imported rows · {coverage.imported} of {coverage.indexed} indexed filings</span>}
        <a href="#filings">Check archive coverage ↗</a>
      </div>

      {exchanges.map(({ id, question, answer, error }) => <article className="argus-exchange" key={id} ref={pending === id ? pendingAnswer : undefined}>
        <h2>{question}</h2>
        {pending === id && <p role="status">ARGUS is researching your question…</p>}
        {error && <p className="argus-error" role="alert">{error}</p>}
        {answer && <><ArgusAnswer answer={answer} onOpen={onOpen} />
          {answer.saved_id && <p className="argus-saved"><a href={savedAnswerLink(answer.saved_id)}>Open saved answer ↗</a>{' · '}
            <a href={`#thread?note=${answer.saved_id}`}>Investigate in THREAD ↗</a></p>}
        </>}
      </article>)}
    </div>
  </section>
}
