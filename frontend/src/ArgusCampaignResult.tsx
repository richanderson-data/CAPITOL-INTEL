import { MemberLink, SourceLink } from './InspectorContext'
import { EvidenceCard, type Evidence } from './argusShared'

type RankedStock = {
  asset: string
  ticker: string | null
  member_count: number
  purchases: number
  sales: number
  records: Evidence[]
}
type ContributionSource = {
  member: string
  district: string
  reported_stock_activity: boolean
  recipient_url: string
  contributions: { id: string; date: string; amount_cents: number; url: string }[]
}

export type CampaignResult = {
  committee_url: string
  bulk_source: string
  archive_month: string
  cycle: number
  archive_member_count: number
  covered_member_count: number
  matching_member_count: number
  stock_member_count: number
  stock_row_count: number
  stocks: RankedStock[]
  sources: ContributionSource[]
}

const month = new Intl.DateTimeFormat('en-US', { month: 'long', year: 'numeric', timeZone: 'UTC' })
const dates = new Intl.DateTimeFormat('en-US', { dateStyle: 'medium', timeZone: 'UTC' })
const dollars = new Intl.NumberFormat('en-US', { style: 'currency', currency: 'USD' })

export function ArgusCampaignResult({ result, onOpen }: {
  result: CampaignResult
  onOpen?: (filingId: string, row: number) => void
}) {
  const archive = month.format(new Date(`${result.archive_month}-01T00:00:00Z`))
  return <div className="argus-campaign">
    <p className="argus-campaign-method">
      Ranked by distinct House members who reported each stock in the {archive} filing archive. The cohort includes campaigns with a positive, itemized direct contribution from AIPAC PAC in the {result.cycle - 1}–{result.cycle} FEC file.
    </p>
    <dl className="argus-brief-stats argus-campaign-stats">
      <div><dt>Campaigns matched</dt><dd>{result.matching_member_count} <small>/ {result.covered_member_count} checked</small></dd></div>
      <div><dt>Members with matching stock rows</dt><dd>{result.stock_member_count}</dd></div>
      <div><dt>Matching stock rows</dt><dd>{result.stock_row_count}</dd></div>
    </dl>
    {result.covered_member_count < result.archive_member_count && <p className="argus-campaign-method">
      The contribution dataset covers {result.covered_member_count} of {result.archive_member_count} reporting members in the archive.
    </p>}
    {result.stocks.length > 0 && <section className="argus-campaign-stocks" aria-label="Reported stocks and filing rows">
      <h3>Reported stocks</h3>
      {result.stocks.map(stock => <details key={`${stock.ticker}:${stock.asset}`}>
        <summary>
          <span>{stock.ticker && <strong>{stock.ticker}</strong>}{stock.asset}</span>
          <span>{stock.member_count} {stock.member_count === 1 ? 'member' : 'members'}</span>
          <span>{stock.purchases} {stock.purchases === 1 ? 'buy' : 'buys'} · {stock.sales} {stock.sales === 1 ? 'sale' : 'sales'}</span>
        </summary>
        <ul className="argus-records" aria-label={`Filing rows for ${stock.ticker || stock.asset}`}>
          {stock.records.map(row => <EvidenceCard row={row} onOpen={onOpen} key={`${row.filing_id}:${row.row_number}`} />)}
        </ul>
      </details>)}
    </section>}
    <details className="argus-campaign-evidence">
      <summary>FEC contribution records <span>{result.sources.length} campaigns</span></summary>
      <p className="argus-campaign-method">A direct contribution is evidence that the PAC contributed to a campaign. The stock observations come from separate House filings.</p>
      <p className="argus-campaign-links"><a href={result.committee_url} target="_blank" rel="noreferrer">AIPAC PAC committee ↗</a>
        <a href={result.bulk_source} target="_blank" rel="noreferrer">FEC data fields ↗</a></p>
      <ul className="argus-campaign-contributions">{result.sources.map(source => <li key={source.district}>
        <div><MemberLink member={{name:source.member,district:source.district,source:source.recipient_url}}><strong>{source.member}</strong></MemberLink> <span>{source.district}</span>
          {source.reported_stock_activity && <span> · Matching stock rows</span>}</div>
        <div className="argus-campaign-links">{source.contributions.map(contribution => <SourceLink key={contribution.id} source={{title:`Campaign contribution to ${source.member}`,url:contribution.url,eventDate:contribution.date,kind:'FEC contribution',excerpt:`${source.member} · ${dollars.format(contribution.amount_cents / 100)} · ${contribution.date}`}}>{dates.format(new Date(contribution.date))} · {dollars.format(contribution.amount_cents / 100)} ↗</SourceLink>)}</div>
      </li>)}</ul>
    </details>
  </div>
}
