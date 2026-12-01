import { test } from 'node:test'
import assert from 'node:assert/strict'
import { rankingForProfile, subjectFromMap, subjectFromRanking } from '../../frontend/src/networkIdentity.ts'
const profile = { name:'Nancy Pelosi', district:'CA11', bioguide:'P000197', fec_source:'https://www.fec.gov/data/candidate/H8CA05035/?cycle=2024' }
const person = { name:'Nancy Pelosi', district:'CA11', candidate_id:'H8CA05035', source:'https://www.fec.gov/data/candidate/H8CA05035/' }
const node = { id:'member:P000197', label:'Nancy Pelosi', detail:'CA11', kind:'member' }
test('explicit FEC identity survives Map to Rankings and Rankings to Map', () => {
  assert.equal(subjectFromMap(node,[profile],{CA11:person}).rankingId,'CA11')
  assert.equal(subjectFromRanking('CA11',person,[profile],[node]).mapId,node.id)
})
test('same district does not join a predecessor or unresolved map identity', () => {
  assert.equal(rankingForProfile(profile,{other:{...person,candidate_id:'H0CA00000',name:'Different Member'}}),undefined)
  assert.equal(subjectFromMap({...node,id:'member:CA11:unverified'},[profile],{CA11:person}).rankingId,undefined)
})
test('full-name/district fallback handles FEC ordering conservatively', () => {
  const p={...profile,fec_source:'https://www.fec.gov/data/candidates/house/?search=Nancy'}
  assert.equal(rankingForProfile(p,{candidate:{...person,name:'PELOSI, NANCY'}}),'candidate')
  assert.equal(rankingForProfile(p,{candidate:{...person,name:'PELOSI, NANCY A'}}),undefined)
})
test('ambiguous matches and missing-year map nodes remain unmatched', () => {
  assert.equal(rankingForProfile(profile,{a:person,b:person}),undefined)
  assert.equal(subjectFromRanking('CA11',person,[profile],[]).mapId,undefined)
})
