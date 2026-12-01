import { SourceLink } from './InspectorContext'
import { ArgusCampaignResult, type CampaignResult } from './ArgusCampaignResult'
import { EvidenceCard, type Evidence } from './argusShared'

export type PublicSource = {
  title: string; publisher: string; url: string; excerpt: string; kind: string; published: string | null
}
type WebSource = PublicSource & { id: number }
type WebResearch = {
  query: string
  sources: WebSource[]
  claims: { text: string; sources: number[]; assessment: string }[]
  unavailable: string[]
  retrieved_at: string
}
type ArchiveAnalysis = {
  archive: string
  group_by: 'asset' | 'member' | 'year'
  rank_by: 'rows' | 'reporters'
  group_count: number
  groups: {
    id: string; label: string; ticker: string | null; asset_type_code: string | null
    rows: number; reporters: number; purchases: number; sales: number; exchanges: number
    source: { filing_id: string; row_number: number } | null
  }[]
}

export type Answer = {
  status: 'answered' | 'no_match' | 'outside_scope'
  summary: string
  model: string | null
  origin?: string
  filters: string[]
  matched_count: number
  records: Evidence[]
  analysis?: ArchiveAnalysis
  campaign?: CampaignResult
  web?: WebResearch
  saved_id?: string
  save_warning?: string
}

const counts = new Intl.NumberFormat('en-US')
const groupLabels = { asset: 'Asset', member: 'Reporting member', year: 'Trade year' }
const assetTypes: Record<string, string> = { ST: 'Stock', CT: 'Crypto', GS: 'Government security', OP: 'Option', ET: 'ETF' }

function ArchiveResult({ analysis, records, totals, onOpen }: {
  analysis: ArchiveAnalysis
  records: Evidence[]
  totals: number
  onOpen?: (filingId: string, row: number) => void
}) {
  const exchanges = analysis.groups.some(group => group.exchanges > 0)
  return <section className="argus-analysis" aria-label="Archive analysis">
    <div className="argus-analysis-meta">
      <span>{analysis.archive} filing archive</span>
      <span>{counts.format(totals)} matching reported rows</span>
      {analysis.group_by !== 'year' && <span>Ranked by {analysis.rank_by === 'reporters' ? 'members' : 'reported rows'}</span>}
      <span>{counts.format(analysis.groups.length)} of {counts.format(analysis.group_count)} groups shown</span>
    </div>
    <div className="argus-analysis-scroll" tabIndex={0} role="region" aria-label="Archive results table">
      <table>
        <thead><tr>
          <th scope="col" aria-sort={analysis.group_by === 'year' ? 'ascending' : undefined}>{groupLabels[analysis.group_by]}</th>
          <th scope="col" aria-sort={analysis.group_by !== 'year' && analysis.rank_by === 'rows' ? 'descending' : undefined}>Rows</th>
          {analysis.group_by !== 'member' && <th scope="col" aria-sort={analysis.group_by !== 'year' && analysis.rank_by === 'reporters' ? 'descending' : undefined}>Members</th>}
          <th scope="col">Purchases</th><th scope="col">Sales</th>
          {exchanges && <th scope="col">Exchanges</th>}
          <th scope="col">Filing example</th>
        </tr></thead>
        <tbody>{analysis.groups.map(group => {
          const source = group.source
          const record = records.find(row => row.filing_id === source?.filing_id && row.row_number === source.row_number)
          return <tr key={group.id}>
            <th scope="row"><strong>{group.ticker || group.label}</strong>
              {(group.ticker || group.asset_type_code) && <small>{[group.ticker ? group.label : null,
                group.asset_type_code && (assetTypes[group.asset_type_code] ?? group.asset_type_code)].filter(Boolean).join(' · ')}</small>}
            </th>
            <td>{counts.format(group.rows)}</td>
            {analysis.group_by !== 'member' && <td>{counts.format(group.reporters)}</td>}
            <td>{counts.format(group.purchases)}</td><td>{counts.format(group.sales)}</td>
            {exchanges && <td>{counts.format(group.exchanges)}</td>}
            <td>{source && (onOpen ? <button type="button" aria-label={`Open filing ${source.filing_id}, row ${source.row_number}`}
              onClick={() => onOpen(source.filing_id, source.row_number)}>#{source.filing_id}.{source.row_number} ↗</button>
              : record && <a href={record.source_url} target="_blank" rel="noreferrer">#{source.filing_id} ↗</a>)}</td>
          </tr>
        })}</tbody>
      </table>
    </div>
    <p>Totals use imported rows. Member counts use normalized filing names, and alternate names may count separately. The cited rows are examples.</p>
    {records.length > 0 && <details><summary>Review filing examples</summary>
      <ul className="argus-records" aria-label="Cited filing examples">
        {records.map(row => <EvidenceCard row={row} key={`${row.filing_id}:${row.row_number}`} onOpen={onOpen} />)}
      </ul>
    </details>}
  </section>
}

export function SourceCard({ source, number }: { source: PublicSource; number?: number }) {
  return <article className="argus-public-source">
    <div className="argus-source-meta">
      <span>{source.kind === 'News headline' ? 'Headline · Review needed' : source.kind}</span>
      {source.published && <time dateTime={source.published}>{source.published}</time>}
    </div>
    <SourceLink source={source}>{number !== undefined ? `${number}. ` : ''}{source.title} ↗</SourceLink>
    <p>{source.publisher}</p>
    {source.excerpt && <details><summary>Source excerpt</summary><p>{source.excerpt}</p></details>}
  </article>
}

function WebResult({ research }: { research: WebResearch }) {
  return <section className="argus-web" aria-label="Public web research">
    <header><h3>Web research</h3><span>{research.sources.length} {research.sources.length === 1 ? 'source' : 'sources'} · {research.retrieved_at.slice(0, 10)}</span></header>
    <p className="argus-web-query">Searched for <strong>{research.query}</strong></p>
    {research.claims.length > 0 && <ul className="argus-claims">{research.claims.map(claim => <li key={claim.text}>
      <p>{claim.text}</p>
      <div><span>{claim.assessment}</span>{claim.sources.map(number => {
        const source = research.sources.find(item => item.id === number)
        return source && <SourceLink key={number} source={source} label={`Source ${number}, ${source.title}`}>[{number}]</SourceLink>
      })}</div>
    </li>)}</ul>}
    {research.unavailable.length > 0 && <p className="argus-web-query">Unavailable this run · {research.unavailable.join(', ')}</p>}
    {research.sources.length > 0 && <div className="argus-public-sources" aria-label="Web sources">
      {research.sources.map(source => <SourceCard key={source.id} source={source} number={source.id} />)}
    </div>}
  </section>
}

export function ArgusAnswer({ answer, onOpen }: { answer: Answer; onOpen?: (filingId: string, row: number) => void }) {
  return <>
    <div className="argus-answer">
      <p role="status">{answer.summary}</p>
      {answer.origin ? <span>{answer.origin}</span> : answer.campaign ? <span>House disclosures · FEC contributions</span> : answer.model && <span>{answer.model} · Local Ollama</span>}
    </div>
    {answer.filters.length > 0 && <div className="argus-filters">
      <span>Search filters</span>
      {answer.filters.map(value => <span key={value}>{value}</span>)}
    </div>}
    {answer.analysis && <ArchiveResult analysis={answer.analysis} records={answer.records} totals={answer.matched_count} onOpen={onOpen} />}
    {!answer.analysis && answer.records.length > 0 && <ul className="argus-records" aria-label="Cited filing rows">
      {answer.records.map(row => <EvidenceCard row={row} key={`${row.filing_id}:${row.row_number}`} onOpen={onOpen} />)}
    </ul>}
    {answer.campaign && <ArgusCampaignResult result={answer.campaign} onOpen={onOpen} />}
    {!answer.analysis && answer.matched_count > answer.records.length && <p>Showing {answer.records.length} of {answer.matched_count} matching evidence rows. Narrow the search to inspect more.</p>}
    {answer.web && <WebResult research={answer.web} />}
    {answer.save_warning && <p className="argus-error" role="status">{answer.save_warning}</p>}
  </>
}
