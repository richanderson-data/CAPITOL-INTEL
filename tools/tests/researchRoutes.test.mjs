import {test} from 'node:test'
import assert from 'node:assert/strict'
import {researchRouteIssue} from '../../frontend/src/researchRoutes.ts'
const id='2e7833c8-436a-4b12-834b-ccf63fc7f567'
const issue=(view,query)=>researchRouteIssue(view,new URLSearchParams(query))
test('malformed saved links cannot silently substitute a different result',()=>{
 for(const view of ['lab','thread']){
  const field=view==='lab'?'run':'case'
  for(const value of ['','not-an-id','../other'])assert.ok(issue(view,`${field}=${value}`))
  assert.equal(issue(view,`${field}=${id}`),null)
  assert.equal(issue(view,''),null)
 }
 for(const field of ['note','prior'])assert.ok(issue('thread',`${field}=invalid`))
})
test('research handoffs require an exact filing row and retain organization/year constraints',()=>{
 assert.equal(issue('thread','filing=20030622&row=1'),null)
 for(const query of ['filing=20030622','row=1','filing=x&row=1','filing=20030622&row=0','filing=20030622&row=1.5','filing=20030622&row=Infinity','group=wrong','year=1999','year=2025x'])assert.ok(issue('thread',query),query)
 assert.equal(issue('thread','group=C00123456&year=2025'),null)
 assert.equal(issue('thread','topic=Congress+trading'),null)
 assert.equal(issue('argus','q=anything'),null)
})
test('event handoffs retain the exact event and reject malformed coordinates',()=>{
 assert.equal(issue('thread','event=house%3A20019040%3A2&asof=2021-08-01'),null)
 for(const q of ['event=not-an-event','event=house%3A..%2Fsecret','event=house%3A20019040%3A2&asof=garbage'])assert.ok(issue('thread',q),q)
})
