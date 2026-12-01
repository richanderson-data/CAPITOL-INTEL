import { useEffect, useState } from 'react'
import { ArgusAnswer, type Answer } from './ArgusAnswer'
import { request } from './argusShared'
import { savedAnswerId,savedAnswerLink,savedQuestionKey } from './savedResearch'
import './saved-research.css'

type Entry={id:string;question:string;summary:string;saved_at:string;evidence_count:number;version_count:number;current_archive:boolean}
type CaseReference={id:string;job_id:string;title:string;status:string;board_id:string|null;updated_at:string}
type Note=Entry & {answer:Answer;versions:{id:string;saved_at:string;evidence_count:number;current_archive:boolean}[];latest_id:string;related_cases:CaseReference[]}
type Results={entries:Entry[];has_more:boolean;total:number;query:string;offset:number}
const date=new Intl.DateTimeFormat(undefined,{dateStyle:'medium',timeStyle:'short'})
const timestamp=(value:string)=>date.format(new Date(value))

export function ArgusLog({visible,onOpen,focusNote,searchQuery='',pageOffset=0}:{visible:boolean;onOpen:(filing:string,row:number)=>void;focusNote:string;searchQuery?:string;pageOffset?:number}) {
  const [query,setQuery]=useState(searchQuery)
  const [offset,setOffset]=useState(pageOffset)
  const [selection,setSelection]=useState(focusNote)
  const [result,setResult]=useState<Results|null>(null)
  const [note,setNote]=useState<Note|null>(null)
  const [listError,setListError]=useState('')
  const [noteError,setNoteError]=useState('')
  const [refresh,setRefresh]=useState(0)
  const [loadingNote,setLoadingNote]=useState(false)
  useEffect(()=>{setSelection(focusNote);setQuery(searchQuery);setOffset(pageOffset)},[focusNote,searchQuery,pageOffset])
  useEffect(()=>{
    if (!visible) return
    const controller=new AbortController()
    setListError('')
    const timer=setTimeout(()=>{
      request<Omit<Results,'query'|'offset'>>(`/api/argus/log?group_questions=true&offset=${offset}&q=${encodeURIComponent(query)}`,{signal:controller.signal})
        .then(value=>{if(!controller.signal.aborted)setResult({...value,query,offset})})
        .catch(error=>{if(!controller.signal.aborted)setListError((error as Error).message)})
    },200)
    return ()=>{controller.abort();clearTimeout(timer)}
  },[visible,query,offset,refresh])
  const results=result?.query===query && result.offset===offset ? result : null
  const parsed=selection ? savedAnswerId(selection) : undefined
  const noteId=selection ? parsed : results?.entries[0]?.id
  useEffect(()=>{
    if(!visible) return
    if(selection && !parsed){setNote(null);setNoteError('This saved-answer link is invalid. Choose an answer from the list.');setLoadingNote(false);return}
    if(!noteId){setNote(null);setNoteError('');setLoadingNote(false);return}
    const controller=new AbortController()
    let timer:ReturnType<typeof setTimeout>
    setNote(null);setNoteError('');setLoadingNote(true)
    async function load(){
      try{
        const value=await request<Note>(`/api/argus/log/${noteId}`,{signal:controller.signal})
        if(!controller.signal.aborted){setNote(value);setLoadingNote(false);setNoteError('')
          if(value.related_cases.some(item=>['queued','running'].includes(item.status)))timer=setTimeout(load,3500)
        }
      }catch(error){if(!controller.signal.aborted){setNoteError((error as Error).message);setLoadingNote(false)}}
    }
    void load()
    return ()=>{controller.abort();clearTimeout(timer)}
  },[visible,noteId,parsed,selection,refresh])
  function search(value:string){setQuery(value);setOffset(0);setSelection('')}
  const selectedOutside=Boolean(note && results && !results.entries.some(entry=>savedQuestionKey(entry.question)===savedQuestionKey(note.question)))
  return <section className="argus-intel saved-answers" aria-labelledby="argus-log-title" hidden={!visible}>
    <header className="saved-answers-heading"><div><h2 id="argus-log-title">Saved answers</h2><p>Answers and citations live here. Investigations live in <a href="#thread">THREAD</a>; job progress lives in <a href="#activity">Activity</a>.</p></div><button type="button" onClick={()=>setRefresh(value=>value+1)}>Refresh saved answers</button></header>
    <div className="saved-answers-search"><label>Find a saved answer<input type="search" maxLength={200} value={query} onChange={event=>search(event.target.value)} placeholder="Question, topic, or saved summary" /></label>{query && <button onClick={()=>search('')}>Clear search</button>}</div>
    <p className="saved-answers-count" role="status">{results ? `${results.total} saved ${results.total===1?'question':'questions'} · repeated questions grouped with earlier answers` : listError ? 'Saved-answer list unavailable.' : 'Finding saved answers…'}</p>
    {listError && <p className="argus-error" role="alert">{listError}</p>}
    {results?.total===0 && <p>{query?'No saved answers match this search.':'Sourced answers saved from Ask ARGUS appear here with their citations.'}</p>}
    {results && results.entries.length===0 && results.total>0 && <p>This page has no answers. <a href={savedAnswerLink('',query)}>Return to the first page →</a></p>}
    <div className="saved-answers-workspace">
      <nav className="saved-answer-list" aria-label="Saved answer questions"><ul>{results?.entries.map(entry=><li key={entry.id}><a href={savedAnswerLink(entry.id,query,offset)} aria-current={note && savedQuestionKey(note.question)===savedQuestionKey(entry.question)?'page':undefined}>
        <strong>{entry.question}</strong><span>{timestamp(entry.saved_at)} · {entry.evidence_count} {entry.evidence_count===1?'reference':'references'}</span><small>{entry.version_count>1?`${entry.version_count} saved answers`:'Saved answer'}{!entry.current_archive && ' · Earlier archive'}</small>
      </a></li>)}</ul>
      {results && (offset>0 || results.has_more) && <div className="saved-answer-pages">{offset>0 && <a href={savedAnswerLink('',query,Math.max(0,offset-20))}>← Newer</a>}{results.has_more && <a href={savedAnswerLink('',query,offset+20)}>Older →</a>}</div>}
      </nav>
      <article className="saved-answer-detail" aria-label="Selected saved answer">
        {loadingNote && <p role="status">Opening saved answer…</p>}
        {noteError && <p className="argus-error" role="alert">Saved answer unavailable. {noteError}</p>}
        {note && note.id===noteId && <>
          <h3>{note.question}</h3><p className="saved-answer-date">Saved {timestamp(note.saved_at)} · {note.evidence_count} {note.evidence_count===1?'reference':'references'}</p>
          {selectedOutside && <p className="saved-answer-notice">This linked answer is outside the displayed results. Its original evidence is shown below.</p>}
          {note.id!==note.latest_id && <p className="saved-answer-notice">Viewing an earlier saved answer. <a href={savedAnswerLink(note.latest_id,query,offset)}>Open the latest answer →</a></p>}
          {!note.current_archive && <p className="saved-answer-notice">Saved against an earlier archive. Original evidence is preserved; current-archive trade shortcuts are disabled.</p>}
          <div className="saved-answer-actions"><a href={savedAnswerLink(note.id,query,offset)}>Link to this answer ↗</a>
            {!note.related_cases.length && <a href={`#thread?note=${note.id}`}>Develop an investigation →</a>}
          </div>
          {note.related_cases.length>0 && <section className="saved-answer-cases" aria-label="Linked THREAD investigations"><h4>Investigations developed from this answer</h4><ul>{note.related_cases.map(item=><li key={item.id}>
            <a href={item.board_id?`#thread?case=${item.board_id}`:'#activity'}>{item.title} →</a><small>{item.status==='completed'?'Saved in THREAD':item.status==='failed'?'Latest research stopped':`Research ${item.status}`}{item.board_id && item.status!=='completed' && ' · Opens the last completed case'}</small>
          </li>)}</ul><details><summary>Develop a separate investigation</summary><p>Create another case only if you want a different research direction.</p><a href={`#thread?note=${note.id}`}>Start from this answer →</a></details></section>}
          {note.versions.length>1 && <details className="saved-answer-versions"><summary>Earlier answers to this question · {note.versions.length}</summary><ul>{note.versions.map(version=><li key={version.id}>
            <a href={savedAnswerLink(version.id,query,offset)} aria-current={version.id===note.id?'page':undefined}>{timestamp(version.saved_at)} · {version.evidence_count} references{version.id===note.latest_id?' · Latest':''}{version.id===note.id?' · Viewing':''}</a>
          </li>)}</ul></details>}
          <ArgusAnswer answer={note.answer} onOpen={note.current_archive?onOpen:undefined}/>
        </>}
        {!noteId && !loadingNote && !noteError && <p>Choose a saved answer to read its evidence.</p>}
      </article>
    </div>
  </section>
}
