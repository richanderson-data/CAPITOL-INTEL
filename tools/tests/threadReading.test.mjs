import { test } from 'node:test'
import assert from 'node:assert/strict'
import { shortAccount,storyEvidence,storyChronology,reviewFindings } from '../../frontend/src/threadReading.ts'
const sources=[{id:1,kind:'House transaction',excerpt:'A reported trade.'},{id:2,kind:'Filed public record',excerpt:'A reported contribution.'},{id:3,kind:'News headline',excerpt:'Unverified headline.'},{id:4,kind:'Filed public record',excerpt:'Connected organization metadata.'}]
const claims=[
 {text:'A total of eight trades were reported.',sources:[1],date:null},
 {text:'A reported trade on January 11.',sources:[1],date:'2023-01-11'},
 {text:'A reported contribution on February 27.',sources:[2],date:'2023-02-27'},
 {text:'The committee lists a connected organization.',sources:[4],date:null},
]
test('brief evidence retains one dated trade and separates sourced context from a headline or inference',()=>{
 const extra=[{text:'Headline rumor.',sources:[3],date:'2023-01-01'},{text:'Claim lacking a retained citation.',sources:[9],date:'2023-01-02'},{text:'Speculative motive.',sources:[2],date:'2023-01-03',kind:'inference'}]
 assert.deepEqual(storyEvidence([...claims,...extra],sources).map(c=>c.text),[claims[2].text,claims[1].text,claims[3].text])
})
test('chronology orders genuine dates, excludes undated/invalid/unverified assertions and preserves the ending',()=>{
 const dated=Array.from({length:8},(_,i)=>({text:`Saved event ${i}`,sources:[1],date:`2023-01-${String(i+1).padStart(2,'0')}`}))
 const result=storyChronology([...dated.reverse(),{text:'Bad calendar date',sources:[1],date:'2023-02-31'},{text:'A rumor',sources:[3],date:'2023-01-09'}],sources)
 assert.equal(result.total,8);assert.equal(result.events.length,5)
 assert.equal(result.events[0].date,'2023-01-01');assert.equal(result.events.at(-1).date,'2023-01-08')
})
test('short reading text preserves complete company names, dates and dollar ranges',()=>{
 const text='Tim Moore reported a purchase of Harley-Davidson, Inc. Common Stock on 2025-01-03 for $1,001–$15,000. A second sourced statement follows. A third remains in the full account.'
 assert.equal(shortAccount(text,1),'Tim Moore reported a purchase of Harley-Davidson, Inc. Common Stock on 2025-01-03 for $1,001–$15,000.')
 assert.ok(shortAccount(text).endsWith('A second sourced statement follows.'))
 assert.equal(shortAccount('',2),'')
})
test('cases without source-backed narrative claims do not get an invented story or chronology',()=>{
 assert.deepEqual(storyEvidence([],sources),[])
 assert.deepEqual(storyChronology([],sources),{events:[],total:0})
})

test('contradictions, corrections and unresolved limits remain exposed without duplicating mirrored flags',()=>{
 const result=reviewFindings({evidence_checks:[{status:'supported',finding:'Trade date verified.'},{status:'conflicting',finding:'Two incompatible amounts.'},{status:'unresolved',finding:'Execution price unavailable.'}],contradictions:['Two incompatible amounts.'],corrections:[{text:'An amended filing supersedes the first report.'}],issues:[{finding:'Document text was unavailable.'}]})
 assert.deepEqual(result.critical,['Two incompatible amounts.','An amended filing supersedes the first report.'])
 assert.deepEqual(result.unresolved,['Execution price unavailable.','Document text was unavailable.'])
 assert.equal(result.supportedCount,1)
})

test('short chronology preserves middle initials, suffixes and organization initials',()=>{
 for(const name of ['Michael A. Collins Jr.','George H. W. Bush','J. P. Morgan','Charles R. Schwab']){
  const first=`${name} reported a purchase on 2025-01-03 for $1,001–$15,000.`
  assert.equal(shortAccount(`${first} The report was filed 2025-02-02.`,1),first)
 }
 assert.equal(shortAccount('U.S. Bancorp filed its report. Another statement.',1),'U.S. Bancorp filed its report.')
})
