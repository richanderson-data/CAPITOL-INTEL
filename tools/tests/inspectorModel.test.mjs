import { test } from 'node:test'
import assert from 'node:assert/strict'
import { groupOrganizationRecords,resolveProfile,safeSourceUrl,houseDocument,cachedDocument,researchSourceDocument } from '../../frontend/src/inspectorModel.ts'
const person={name:'Josh Gottheimer',district:'NJ05',bioguide:'G000583',fec_source:'https://www.fec.gov/data/candidates/house/?search=Josh'}
test('reported full identity resolves without assigning district successors',()=>{
 assert.equal(resolveProfile({name:'Hon. Josh Gottheimer',district:'NJ05'},[person]),person)
 assert.equal(resolveProfile({name:'Other Member',district:'NJ05'},[person]),undefined)
 assert.equal(resolveProfile({name:'Josh Gottheimer',district:'NJ06'},[person]),undefined)
 assert.equal(resolveProfile({name:'Josh Gottheimer'},[person]),undefined)
})
test('explicit identity and conservative FEC fallback reject conflicts and duplicates',()=>{
 assert.equal(resolveProfile({name:'GOTTHEIMER, JOSH',district:'NJ05',candidateId:'H6NJ05171'},[person]),person)
 assert.equal(resolveProfile({name:'Josh Gottheimer',district:'NJ05',candidateId:'H6NJ05171'},[{...person,fec_source:'https://www.fec.gov/data/candidate/H0AA00000/'}]),undefined)
 assert.equal(resolveProfile({name:'Josh Gottheimer',bioguide:'G000583'},[person,person]),undefined)
})
test('only public web source links and canonical House PDF identities are accepted',()=>{
 assert.equal(safeSourceUrl('javascript:alert(1)'), '')
 assert.equal(safeSourceUrl('https://user:secret@example.org/'),'')
 assert.equal(houseDocument('https://fake.example/public_disc/ptr-pdfs/2025/20030622.pdf'),null)
 assert.deepEqual(houseDocument('https://disclosures-clerk.house.gov/public_disc/ptr-pdfs/2025/20030622.pdf'),{year:2025,id:'20030622'})
})
test('saved PDF preview requires the same filing, original URL, fingerprint and local endpoint',()=>{
 const source={title:'A filing',url:'https://disclosures-clerk.house.gov/public_disc/ptr-pdfs/2025/20030622.pdf',filingId:'20030622',sha256:'a'.repeat(64)}
 const record={filing_id:'20030622',source_url:source.url,sha256:source.sha256,cached_pdf_url:'/api/filings/20030622/pdf'}
 assert.equal(cachedDocument(source,record),record.cached_pdf_url)
 assert.equal(cachedDocument({...source,filingId:'20030623'},record),undefined)
 assert.equal(cachedDocument({...source,sha256:'b'.repeat(64)},record),undefined)
 assert.equal(cachedDocument(source,{...record,cached_pdf_url:'https://example.org/a.pdf'}),undefined)
})

test('research dates retain event/filing semantics instead of assuming publication',()=>{
 const trade=researchSourceDocument({title:'Trade',url:'https://example.org',kind:'House transaction',published:'2023-01-11'})
 assert.equal(trade.published,null);assert.equal(trade.eventDate,'2023-01-11')
 const fec=researchSourceDocument({title:'Contribution',url:'https://example.org',kind:'Filed public record',published:'2023-02-27'})
 assert.equal(fec.dateBasis,'Source record date')
 const sec=researchSourceDocument({title:'10-Q',url:'https://example.org',kind:'Filed public record',published:'2025-04-30',date_basis:'SEC filing date'})
 assert.equal(sec.dateBasis,'SEC filing date')
})


test('organization groups retain dated evidence without merging different candidate identities',()=>{
 const person={name:'Nancy Pelosi',district:'CA11',candidateId:'H8CA05035'}
 const record={member:person,date:'2023-10-12',relation:'Direct campaign contribution',url:'https://example.org/2023',amount:3000}
 const later={...record,date:'2024-05-24',url:'https://example.org/2024',amount:5000}
 const other={...record,member:{...person,candidateId:'OTHER'}}
 const groups=groupOrganizationRecords([record,later,other])
 assert.equal(groups.length,2)
 assert.deepEqual(groups[0].records,[record,later])
 assert.equal(groups[1].records[0],other)
 assert.equal(groupOrganizationRecords([{...record,member:{name:'Unresolved'}},{...later,member:{name:'Unresolved'}}]).length,2)
})
