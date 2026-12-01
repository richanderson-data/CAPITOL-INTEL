import type { NarrativeClaim } from './threadModel'
export type ReadingSource = { id:number; kind:string; excerpt?:string; pin_id?:string; content_status?:string }
const leads = new Set(['news headline','search result','background'])
export function shortAccount(text: string, count = 2) {
  const value = text.trim()
  const sentences: string[] = []
  for (const item of new Intl.Segmenter('en', {granularity:'sentence'}).segment(value)) {
    if (sentences.length && (/\b(?:Inc|Corp|Ltd|Co|U\.S|U\.K|D\.C|Mr|Mrs|Ms|Dr|Sen|Rep|Jr|Sr|vs|No)\.\s*$/i.test(sentences.at(-1)!) || /(?:^|\s)[A-Z]\.\s*$/.test(sentences.at(-1)!))) sentences[sentences.length-1] += item.segment
    else sentences.push(item.segment)
  }
  return sentences.slice(0,count).join('').trim()
}
function sourced(claim: NarrativeClaim, sources: Map<number,ReadingSource>) {
  return !['inference','hypothesis','speculation'].includes(claim.kind ?? '') && claim.sources.length > 0 && claim.sources.every(id=>{
    const source=sources.get(id)
    return source && Boolean(source.excerpt?.trim()) && !leads.has(source.kind.toLowerCase())
  })
}
export function storyEvidence(claims: NarrativeClaim[], sourceList: ReadingSource[], limit=3) {
  const sources = new Map(sourceList.map(source=>[source.id,source]))
  const valid = claims.filter(claim=>sourced(claim,sources))
  const context = valid.filter(claim=>claim.sources.some(id=>sources.get(id)?.kind !== 'House transaction'))
  const datedTrades = valid.filter(claim=>claim.date && claim.sources.every(id=>sources.get(id)?.kind === 'House transaction'))
  const ordered = [context[0],datedTrades[0],...context.slice(1),...datedTrades.slice(1),...valid].filter((claim):claim is NarrativeClaim=>Boolean(claim))
  return ordered.filter((claim,index)=>ordered.findIndex(other=>other.text===claim.text)===index).slice(0,limit)
}
function validDate(day: string | null) {
  return Boolean(day && /^\d{4}-\d{2}-\d{2}$/.test(day) && !Number.isNaN(Date.parse(day)) && new Date(day).toISOString().slice(0,10)===day)
}
export function storyChronology(claims: NarrativeClaim[], sourceList: ReadingSource[], limit=5) {
  const sources = new Map(sourceList.map(source=>[source.id,source]))
  const dated = claims.filter(claim=>validDate(claim.date) && sourced(claim,sources)).sort((a,b)=>a.date!.localeCompare(b.date!))
  const unique = dated.filter((claim,index)=>dated.findIndex(other=>other.date===claim.date && other.text===claim.text)===index)
  if (unique.length<=limit) return {events:unique,total:unique.length}
  // Spread the preview across the entire sequence rather than hiding its ending.
  const indices = Array.from({length:limit},(_,index)=>Math.round(index*(unique.length-1)/(limit-1)))
  return {events:indices.map(index=>unique[index]),total:unique.length}
}

type ReviewIssue = string | { finding?:string; text?:string }
export function reviewFindings(verification?: { evidence_checks:{status:string;finding:string}[]; contradictions?:ReviewIssue[];corrections?:ReviewIssue[];issues?:ReviewIssue[] }) {
  const checks=verification?.evidence_checks ?? []
  const text=(issue:ReviewIssue)=>typeof issue==='string' ? issue : issue.finding ?? issue.text ?? ''
  const distinct=(items:string[])=>[...new Set(items.map(value=>value.trim()).filter(Boolean))]
  return {
    critical:distinct([...checks.filter(check=>['conflicting','superseded'].includes(check.status)).map(check=>check.finding),...(verification?.contradictions ?? []).map(text),...(verification?.corrections ?? []).map(text)]),
    unresolved:distinct([...checks.filter(check=>check.status==='unresolved').map(check=>check.finding),...(verification?.issues ?? []).map(text)]),
    supportedCount:checks.filter(check=>check.status==='supported').length,
  }
}
