import { MemberLink, SourceLink } from './InspectorContext'
export type Evidence = {
  filing_id: string
  row_number: number
  member_name: string
  asset_name: string
  ticker: string | null
  action: 'Purchase' | 'Sale' | 'Exchange'
  trade_date: string
  amount_min_usd: number
  amount_max_usd: number
  source_url: string
  description: string | null
  comments: string | null
}

const dollars = new Intl.NumberFormat('en-US', { style: 'currency', currency: 'USD', maximumFractionDigits: 0 })
const dates = new Intl.DateTimeFormat('en-US', { month: 'short', day: 'numeric', year: 'numeric', timeZone: 'UTC' })

export async function request<T>(url: string, options?: RequestInit): Promise<T> {
  const response = await fetch(url, options)
  if (!response.ok) {
    const failure = await response.json().catch(() => null)
    throw new Error(typeof failure?.detail === 'string' ? failure.detail : `The request failed (${response.status}).`)
  }
  return response.json() as Promise<T>
}

export function EvidenceCard({ row, onOpen }: { row: Evidence; onOpen?: (filingId: string, row: number) => void }) {
  const reference = `#${row.filing_id} · Row ${row.row_number}`
  return <li className="argus-record">
    <div className="argus-record-head">
      <span>{reference}</span>
      {row.ticker && <span>{row.ticker}</span>}
    </div>
    <strong>{row.asset_name}</strong>
    <p><MemberLink member={{name:row.member_name.replace(/^Hon\. /, ''),source:row.source_url}} /> · {row.action} · {dates.format(new Date(row.trade_date))}</p>
    <p className="argus-amount">{dollars.format(row.amount_min_usd)}–{dollars.format(row.amount_max_usd)}</p>
    {(row.comments || row.description) && <details><summary>As filed</summary>
      {row.description && <p>{row.description}</p>}
      {row.comments && <p>{row.comments}</p>}
    </details>}
    <div className="argus-record-links">
      {onOpen && <button type="button" aria-label={`Open filing ${row.filing_id}, row ${row.row_number}`}
        onClick={() => onOpen(row.filing_id, row.row_number)}>Inspect row ↗</button>}
      <SourceLink source={{title:`House filing ${row.filing_id}`,url:row.source_url,filingId:row.filing_id,row:row.row_number,eventDate:row.trade_date}}>Inspect source ↗</SourceLink>
    </div>
  </li>
}
