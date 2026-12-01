import { useEffect, useRef, useState } from 'react'
import './vault.css'
import { MemberLink, SourceLink } from './InspectorContext'

type VaultRecord = {
  filing_id: string
  name: string
  filed: string
  index_year: number
  district: string
  status: 'Imported' | 'Needs review' | 'Source unavailable'
  reason?: string
  sha256?: string
  cached_pdf_url: string | null
  source_url: string
  transactions: { row_number: number; asset_name: string; ticker: string | null }[]
}

export type VaultIndex = { month: string; label: string; indices: { year: number; url: string }[]; records: VaultRecord[] }

const filingDate = new Intl.DateTimeFormat('en-US', { month: 'short', day: 'numeric', year: 'numeric', timeZone: 'UTC' })
const pageSize = 30

export function FilingsCoverage({ index, filingId, onOpen }: {
  index: VaultIndex | null
  filingId?: string
  onOpen: (filingId: string, row: number) => void
}) {
  const [query, setQuery] = useState(filingId ?? '')
  const [status, setStatus] = useState('')
  const [year, setYear] = useState('')
  const [page, setPage] = useState(0)
  const title = useRef<HTMLHeadingElement>(null)
  const focusedRecord = useRef<HTMLHeadingElement>(null)
  useEffect(() => {
    if (!index) return
    const heading = focusedRecord.current ?? title.current
    heading?.focus({ preventScroll: true })
    heading?.scrollIntoView({ block: 'nearest' })
  }, [filingId, index])
  const term = query.trim().toLowerCase()
  const records = (index?.records ?? []).filter(record => !year || String(record.index_year) === year)
  const imported = records.filter(r => r.status === 'Imported').length
  const unavailable = records.filter(r => r.status === 'Source unavailable').length
  const matches = records.filter(record => {
    const keywords = [record.name, record.filing_id, ...record.transactions.map(tx => tx.ticker ?? '')]
    return (!status || record.status === status) && keywords.some(value => value.toLowerCase().includes(term))
  })
  const pageCount = Math.ceil(matches.length / pageSize)
  const changePage = (next: number) => {
    setPage(next)
    document.getElementById('vault-index-title')?.focus()
  }

  return <section className="vault" aria-labelledby="vault-title">
    <header className="vault-masthead">
      <div className="vault-identity">
        <h1 id="vault-title" ref={title} tabIndex={-1}>Filings <em>&amp; Coverage</em></h1>
        <p>House periodic transaction reports indexed in {index?.label ?? 'the Clerk’s archive'}. Trade dates may be earlier.</p>
      </div>
      <div className="vault-coverage" aria-label="Archive coverage">
        <dl>
          <div><dt>Indexed filings</dt><dd>{index ? records.length : '—'}</dd></div>
          <div><dt>Imported</dt><dd>{index ? imported : '—'}</dd></div>
          <div><dt>Need review</dt><dd>{index ? records.length - imported - unavailable : '—'}</dd></div>
          {unavailable > 0 && <div><dt>Unavailable</dt><dd>{unavailable}</dd></div>}
        </dl>
        <div className="vault-coverage-strip" aria-hidden="true"><span style={{ width: `${records.length ? imported * 100 / records.length : 0}%` }} /></div>
      </div>
    </header>
    <section className="vault-register" aria-labelledby="vault-index-title">
      <header className="vault-register-head">
        <h2 id="vault-index-title" tabIndex={-1}>House filing index</h2>
        {index && <div className="vault-links">{index.indices.filter(item => !year || String(item.year) === year).map(item =>
          <a key={item.year} href={item.url} aria-label={`Download ${item.year} House index ZIP`}>{item.year} ZIP <span aria-hidden="true">↗</span></a>)}</div>}
      </header>
      <div className="vault-filters">
        <label>Search filings<input type="search" value={query} onChange={event => { setQuery(event.target.value); setPage(0) }} placeholder="Member, ticker, or filing ID" /></label>
        <label>Index year<select value={year} onChange={event => { setYear(event.target.value); setPage(0) }}>
          <option value="">All index years</option>{index?.indices.map(item => <option key={item.year}>{item.year}</option>)}
        </select></label>
        <label>Import status<select value={status} onChange={event => { setStatus(event.target.value); setPage(0) }}>
          <option value="">All filings</option><option>Imported</option><option>Needs review</option>{unavailable > 0 && <option>Source unavailable</option>}
        </select></label>
      </div>
      <div className="vault-filter-note">
        <p role="status">{index ? `${matches.length} matching filing${matches.length === 1 ? '' : 's'}` : 'Loading filing index…'}</p>
        <p>Ticker search covers imported rows.</p>
      </div>
      {index && !matches.length && <p className="vault-empty">No filings match this search and import status.</p>}
      {matches.slice(page * pageSize, (page + 1) * pageSize).map(record => <article className="vault-record" key={record.filing_id}>
        <div className="vault-entry">
          <div className="vault-document"><span>Filing</span><strong>#{record.filing_id}</strong></div>
          <div className="vault-member">
            <h3 ref={record.filing_id === filingId ? focusedRecord : undefined} tabIndex={record.filing_id === filingId ? -1 : undefined}><MemberLink member={{name:record.name,district:record.district,source:record.source_url}} /></h3>
            <p>Filed <time dateTime={record.filed}>{filingDate.format(new Date(record.filed))}</time> <span aria-hidden="true">·</span> {record.district}</p>
            <div className="vault-links">
              <SourceLink label={`Inspect source for House filing ${record.filing_id}`} source={{title:`House filing ${record.filing_id}`,url:record.source_url,filingId:record.filing_id,sha256:record.sha256}}>Inspect source ↗</SourceLink>
              {record.cached_pdf_url && <a href={record.cached_pdf_url} target="_blank" rel="noreferrer">Cached PDF</a>}
            </div>
          </div>
          <div className="vault-review">
            <strong className="vault-status" data-status={record.status}>{record.status}</strong>
            <p>{record.reason ?? `${record.transactions.length} transaction ${record.transactions.length === 1 ? 'row' : 'rows'}`}</p>
          </div>
        </div>
        {record.transactions.length > 0 && <details className="vault-rows" open={(record.filing_id === filingId || (term && record.transactions.some(tx => tx.ticker?.toLowerCase().includes(term)))) || undefined}>
          <summary>Inspect transactions</summary>
          <ul>{record.transactions.map(tx => <li key={tx.row_number}><button type="button" onClick={() => onOpen(record.filing_id, tx.row_number)}>
            <span>Row {tx.row_number}</span> {tx.asset_name}{tx.ticker && ` (${tx.ticker})`} <span aria-hidden="true">↗</span>
          </button></li>)}</ul>
        </details>}
      </article>)}
      {pageCount > 1 && <nav className="archive-pagination" aria-label="Filing pages">
        <button type="button" disabled={page === 0} onClick={() => changePage(page - 1)}>Previous</button>
        <span role="status">Page {page + 1} of {pageCount}</span>
        <button type="button" disabled={page + 1 >= pageCount} onClick={() => changePage(page + 1)}>Next</button>
      </nav>}
    </section>
  </section>
}
