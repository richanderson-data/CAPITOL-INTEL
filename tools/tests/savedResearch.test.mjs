import {test} from 'node:test'
import assert from 'node:assert/strict'
import {savedAnswerLink,savedAnswerId,savedOffset} from '../../frontend/src/savedResearch.ts'
test('saved answer links retain the exact artifact and encoded search context',()=>{
 const id='2e7833c8-436a-4b12-834b-ccf63fc7f567'
 const link=savedAnswerLink(id,'A&B / stocks',20)
 const params=new URLSearchParams(link.split('?')[1])
 assert.equal(link.split('?')[0],'#argus-saved')
 assert.equal(params.get('answer'),id);assert.equal(params.get('q'),'A&B / stocks');assert.equal(params.get('offset'),'20')
 assert.equal(savedAnswerLink(),'#argus-saved')
 assert.equal(savedAnswerId(id.toUpperCase()),id);assert.equal(savedAnswerId('not-an-answer'),null)
})
test('saved result pagination clamps malformed and excessive route offsets',()=>{
 for(const v of ['oops','Infinity','-20',null])assert.equal(savedOffset(v),0)
 assert.equal(savedOffset('21.8'),21);assert.equal(savedOffset('999999999'),1000000)
})
