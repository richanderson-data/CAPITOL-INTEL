import {useEffect,useState} from 'react'
import {SourceLink} from './InspectorContext'
import {request} from './argusShared'
import './review-radar.css'
type Reference={filing_id:string;row:number|null;url:string;sha256:string;trade_date:string;asset_name:string;action:string}
type Check={label:string;points:number;maximum:number;available:boolean;detail:string;references:Reference[]}
type Review={score:number|null;status:string;reason:string|null;checks:Check[];checks_available:number;checks_total:number;method:{version:string;meaning:string;rules:string[];limits:string;timing_note:string;guidance_url:string}}
export function ReviewRadar({filing,row,eventId,asOf}:{filing:string;row:number;eventId?:string;asOf?:string}){
 const [data,setData]=useState<Review|null>(null)
 const [error,setError]=useState('')
 const [retry,setRetry]=useState(0)
 useEffect(()=>{
  const controller=new AbortController()
  setData(null);setError('')
  request<Review>(eventId?`/api/events/${encodeURIComponent(eventId)}/score?as_of=${encodeURIComponent(asOf??'2025-12-31')}`:`/api/review-priority/${filing}/${row}`,{signal:controller.signal}).then(result=>{if(!controller.signal.aborted)setData(result)}).catch(failure=>{if(!controller.signal.aborted)setError((failure as Error).message)})
  return ()=>controller.abort()
 },[filing,row,eventId,asOf,retry])
 const flags=data?.checks.filter(check=>check.points>0) ?? []
 return <section className="review-radar" aria-labelledby="review-radar-title" data-level={data?.score==null?'unknown':data.score>=50?'high':data.score>0?'flagged':'low'}>
  <header><div><span className="review-radar-eyebrow">DISCLOSURE SIGNALS</span><h3 id="review-radar-title">Suspicious Factor</h3></div><strong className="review-radar-score">{data?.score ?? '—'}{data?.score!=null && <small>/100</small>}</strong></header>
  {!data && !error && <p role="status">Checking this disclosure…</p>}
  {error && <p role="alert">Score unavailable. <button onClick={()=>setRetry(value=>value+1)}>Retry</button></p>}
  {data && <>
   <p className="review-radar-verdict">{data.score==null?'Not scored':flags.length?flags.map(check=>check.label).join(' · '):'No enabled review flags observed.'}</p>
   {data.reason && <p>{data.reason}</p>}
   <p className="review-radar-caution">Research signals, not a corruption or insider-trading verdict.</p>
   {data.score!=null && <p className="review-radar-coverage">{data.checks_available} of {data.checks_total} checks available · imported records only</p>}
   <details><summary>Why this score?</summary><ul className="review-radar-checks">{data.checks.map(check=><li key={check.label}><div><strong>{check.label}</strong><span>{check.available?`+${check.points} / ${check.maximum}`:'Insufficient data'}</span></div><p>{check.detail}</p>
    {check.points>0 && <details><summary>Supporting filing rows · {check.references.length}</summary><ul>{check.references.map(ref=><li key={`${ref.filing_id}:${ref.row}`}><SourceLink source={{title:`House filing ${ref.filing_id} · row ${ref.row}`,url:ref.url,filingId:ref.filing_id,row:ref.row??undefined,sha256:ref.sha256,eventDate:ref.trade_date}}>{ref.trade_date} · {ref.asset_name} · {ref.action} ↗</SourceLink></li>)}</ul></details>}
   </li>)}</ul><p>{data.method.meaning}</p><p>{data.method.limits}</p></details>
   <details className="review-radar-method"><summary>Scoring method · {data.method.version}</summary><ol>{data.method.rules.map(rule=><li key={rule}>{rule}</li>)}</ol><p>{data.method.timing_note}</p><p>Comparisons use earlier trade dates that had been filed by this disclosure’s index date. Amended filings are excluded. Reported names and stated owners must match; missing ownership skips pattern checks.</p><a href={data.method.guidance_url} target="_blank" rel="noreferrer">House disclosure guidance ↗</a></details>
  </>}
 </section>
}
