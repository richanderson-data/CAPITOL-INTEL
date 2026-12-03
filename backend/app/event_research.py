"""Queryable point-in-time disclosure events with exports and exact source coordinates."""
from collections import Counter
from datetime import date
import csv,io,json,hashlib

from fastapi import APIRouter,HTTPException,Query,Request
from fastapi.responses import StreamingResponse

from .hf_disclosures import as_of_day,event_versions_at

router=APIRouter(prefix='/api/events',tags=['Reconciled events'])


def available(catalog,as_of=None):
    if catalog is None:raise HTTPException(503,'The verified Hugging Face snapshot is not installed. Run the documented data import.')
    day=(as_of.isoformat() if isinstance(as_of,date) else as_of) or catalog['coverage']['default_as_of']
    latest=catalog['provenance']['upstream_generated_at'][:10]
    if day>latest or day<'1900-01-01':raise HTTPException(422,'Choose an as-of date no later than the pinned snapshot date.')
    return event_versions_at(catalog['events'],as_of_day(day)),day


def filter_events(events,search='',member='',year=None,owner='',asset=''):
    terms=search.casefold().split()
    return [e for e in events if (not member or e['member_id']==member) and (not year or (e['trade_date'] or '').startswith(str(year)))
            and (not owner or e['owner']==owner) and (not asset or e['asset_type_code']==asset)
            and (search.casefold().strip()==e['event_id'].casefold() if search.casefold().strip().startswith('house:') else all(term in ' '.join(str(e.get(k) or '') for k in ['event_id','member_name','filer_name_as_reported','asset_name','ticker','filing_id']).casefold() for term in terms))]


def possible_repeat_groups(events):
    """Presentation candidates only: never merge event identities or change analytics.

    Work on active, filtered versions. Repeated-looking rows within one document
    are ambiguous separate trades, so do not collapse that whole candidate set.
    """
    buckets={}
    for event in events:
        fields=('member_id','owner','owner_code_raw','action','partial_sale','trade_date',
                'asset_name','ticker','asset_type_code','amount_min_usd','amount_max_usd')
        values=tuple(event.get(field) for field in fields)
        complete=all(event.get(field) not in (None,'') for field in
                     ('member_id','owner','action','trade_date','asset_name','asset_type_code','amount_min_usd','amount_max_usd'))
        key=('candidate',*values) if complete else ('single',event['event_id'])
        buckets.setdefault(key,[]).append(event)
    groups=[]
    for key,records in buckets.items():
        if len(records)>1 and len({e['filing_id'] for e in records})==len(records):
            identifier='possible-repeat:'+hashlib.sha256(json.dumps(key,default=str).encode()).hexdigest()[:20]
            groups.append({'id':identifier,'records':records})
        else:
            groups.extend({'id':e['event_id'],'records':[e]} for e in records)
    # Preserve the caller's ranking, even when matching records were far apart.
    positions={e['event_id']:i for i,e in enumerate(events)}
    return sorted(groups,key=lambda group:min(positions[e['event_id']] for e in group['records']))


def repeat_annotations(events):
    return {event['event_id']:{'possible_repeat_group':group['id'],'possible_repeat_filings':len(group['records'])}
            for group in possible_repeat_groups(events) if len(group['records'])>1 for event in group['records']}


def event_rows_for_scoring(events):
    owners={'spouse':'SP','joint':'JT','dependent':'DC','dependent_child':'DC','dependent child':'DC','self':'SELF'}
    result=[];entries=[]
    for position,e in enumerate(events,1):
        row={'filing_id':e['filing_id'],'row_number':position,'member_name':e['member_name'],'state_district':e['state_district'] or '',
             'asset_name':e['asset_name'],'asset_type_code':e['asset_type_code'] or '', 'ticker':e['ticker'],'action':e['action'].title(),
             'trade_date':e['trade_date'],'owner_code':owners.get(e['owner']),'amount_min_usd':e['amount_min_usd'],
             'amount_max_usd':e['amount_max_usd'],'comments':'Filing status: Amended' if e['version']>1 else None,
             'source_url':e['source_url'],'source_sha256':e['source_sha256'],'_member_id':e['member_id'],
             '_event_id':e['event_id'],'_source_row_index':e['source_row_index'],'_event_version':e['version']}
        # Missing amounts must remain missing, not fabricated zeros. Comparisons skip these rows.
        result.append(row);entries.append({'filing_id':e['filing_id'],'filed':e['filing_date']})
    return result,entries


def event_scores(events):
    from .review_priority import build_index,key
    rows,entries=event_rows_for_scoring(events)
    result=build_index(rows,entries)
    return {row['_event_id']:result[key(row)] for row in rows}


def summary(catalog,events,day):
    return {'as_of':day,'coverage':catalog['coverage'],'provenance':catalog['provenance'],
            'active_events':len(events),'members':[{'id':key,'name':name} for key,name in sorted({(e['member_id'],e['member_name']) for e in events},key=lambda p:p[1])],
            'years':sorted({e['trade_date'][:4] for e in events if e['trade_date']},reverse=True),
            'owners':sorted({e['owner'] for e in events if e['owner']}),'asset_codes':sorted({e['asset_type_code'] for e in events if e['asset_type_code']}),
            'availability_note':catalog['availability_note']}


@router.get('/summary')
def overview(request:Request,as_of:date|None=None):
    catalog=request.app.state.event_catalog;events,day=available(catalog,as_of)
    return summary(catalog,events,day)


@router.get('/export')
def export(request:Request,as_of:date|None=None,search:str=Query('',max_length=200),member:str=Query('',max_length=20),
           year:int|None=Query(None,ge=1900,le=2100),owner:str=Query('',max_length=30),asset:str=Query('',max_length=10)):
    catalog=request.app.state.event_catalog;events,day=available(catalog,as_of)
    selected=filter_events(events,search,member,year,owner,asset)
    fields=['event_id','version','member_id','member_name','owner','action','trade_date','filing_date','available_at','superseded_at',
            'asset_name','ticker','asset_type_code','amount_min_usd','amount_max_usd','filing_id','source_row_index','source_url','source_sha256',
            'possible_repeat_group','possible_repeat_filings']
    annotations=repeat_annotations(selected)
    def generate():
        buffer=io.StringIO();writer=csv.DictWriter(buffer,fieldnames=['dataset_revision','as_of',*fields])
        writer.writeheader();yield buffer.getvalue();buffer.seek(0);buffer.truncate(0)
        for event in selected:
            record={'dataset_revision':catalog['provenance']['revision'],'as_of':day,**{key:event.get(key) for key in fields},**annotations.get(event['event_id'],{})}
            # Prevent spreadsheet formulas when a public source string begins with a control character.
            record={key:("'"+value if isinstance(value,str) and value.startswith(('=','+','-','@','\t','\r')) else value) for key,value in record.items()}
            writer.writerow(record);yield buffer.getvalue();buffer.seek(0);buffer.truncate(0)
    return StreamingResponse(generate(),media_type='text/csv',headers={'Content-Disposition':f'attachment; filename="capitol-events-{day}.csv"'})


@router.get('')
def query(request:Request,as_of:date|None=None,search:str=Query('',max_length=200),member:str=Query('',max_length=20),
          year:int|None=Query(None,ge=1900,le=2100),owner:str=Query('',max_length=30),asset:str=Query('',max_length=10),
          offset:int=Query(0,ge=0,le=1_000_000),sort:str=Query('recent',pattern='^(recent|priority)$'),group_repeats:bool=False):
    catalog=request.app.state.event_catalog;events,day=available(catalog,as_of)
    selected=filter_events(events,search,member,year,owner,asset)
    scores=request.app.state.event_score_cache.get(day)
    if sort=='priority' and scores is None:
        scores=event_scores(events)
        if len(request.app.state.event_score_cache)>=3:request.app.state.event_score_cache.clear()
        request.app.state.event_score_cache[day]=scores
    selected.sort(key=lambda e:((scores[e['event_id']]['score'] if scores and scores[e['event_id']]['score'] is not None else -1) if sort=='priority' else 0,e['trade_date'] or '',e['event_id']),reverse=True)
    groups=possible_repeat_groups(selected)
    def entry(event):
        return {**event,'suspicious_factor':scores[event['event_id']]['score'] if scores else None}
    if group_repeats:
        entries=[{**entry(group['records'][0]),'display_group_id':group['id'],
                  'possible_repeat_records':[entry(e) for e in group['records']] if len(group['records'])>1 else []}
                 for group in groups[offset:offset+50]]
    else:
        entries=[entry(e) for e in selected[offset:offset+50]]
    display_total=len(groups) if group_repeats else len(selected)
    labels=Counter((e['ticker'],e['asset_name'],e['asset_type_code']) for e in selected)
    top=[{'ticker':key[0],'asset':key[1],'code':key[2],'events':n} for key,n in labels.most_common(5)]
    return {'entries':entries,'total':len(selected),'display_total':display_total,
            'possible_repeat_groups':sum(len(group['records'])>1 for group in groups),
            'members':len({e['member_id'] for e in selected}),'top_asset_labels':top,
            'has_more':offset+50<display_total,'as_of':day,'revision':catalog['provenance']['revision']}



@router.get('/{event_id}/versions')
def versions(event_id:str,request:Request,as_of:date|None=None):
    catalog=request.app.state.event_catalog
    if catalog is None:raise HTTPException(503,'The event snapshot is unavailable.')
    items=sorted([e for e in catalog['events'] if e['event_id']==event_id],key=lambda e:e['version'],reverse=True)
    if not items:raise HTTPException(404,'This event is not in the selected House sample.')
    active,day=available(catalog,as_of)
    return {'versions':items,'provenance':catalog['provenance'],'selected':next((e for e in active if e['event_id']==event_id),None),'as_of':day}


@router.get('/{event_id}/score')
def score(event_id:str,request:Request,as_of:date|None=None):
    from .review_priority import METHOD
    catalog=request.app.state.event_catalog;events,day=available(catalog,as_of)
    scores=request.app.state.event_score_cache.get(day)
    if scores is None:
        scores=event_scores(events)
        if len(request.app.state.event_score_cache)>=3:request.app.state.event_score_cache.clear()
        request.app.state.event_score_cache[day]=scores
    if event_id not in scores:raise HTTPException(404,'This event has no active version at the selected as-of date.')
    return {**scores[event_id],'method':METHOD}


def research_sources(catalog,event_id,as_of=None):
    if catalog is None:raise ValueError('The verified Hugging Face snapshot is not installed.')
    events,day=available(catalog,as_of)
    target=next((e for e in events if e['event_id']==event_id),None)
    if target is None:raise ValueError('The selected event is not available at this disclosure cutoff.')
    related=[e for e in events if e['member_id']==target['member_id'] and e['asset_name'].casefold()==target['asset_name'].casefold()
             and e['ticker']==target['ticker'] and e['owner']==target['owner'] and e['event_id']!=target['event_id']]
    selected=[target,*sorted(related,key=lambda e:e['trade_date'] or '',reverse=True)[:15]]
    sources=[]
    annotations=repeat_annotations(events)
    for e in selected:
        def dollars(value):return 'not disclosed' if value is None else f'${value:,.2f}'
        quote=(f"{e['member_name']} reported a {e['action']} of {e['asset_name']} on {e['trade_date']}, in the disclosed range "
               f"{dollars(e['amount_min_usd'])}–{dollars(e['amount_max_usd'])}. Reported owner: {e['owner']}. "
               f"The report was filed {e['filing_date']}. This normalized event version became available at {e['available_at']}.")
        if e['event_id'] in annotations:
            quote+=' Possible repeated disclosure: matching details occur in another active filing. Separate underlying trades remain possible; events have not been merged or removed from analytical counts.'
        sources.append({'kind':'House transaction','title':e['asset_name'],'publisher':'Clerk of the U.S. House via the pinned Hugging Face dataset',
                        'url':e['source_url'],'excerpt':quote,'published':None,'event_date':e['trade_date'],'filing_date':e['filing_date'],
                        'date_basis':'Reported trade date; availability is filing-derived, not an observed posting time',
                        'reporting_member':e['member_name'],'district':e['state_district'],'observation_key':e['event_id'],
                        'snapshot_version':catalog['provenance']['revision']+':'+str(e['version']),
                        'content_status':'Structured normalized filing event; original PDF requires verification',
                        'event_reference':{'event_id':e['event_id'],'version':e['version'],'as_of':day,'source_row_index':e['source_row_index'],
                                           'revision':catalog['provenance']['revision'],'source_sha256':e['source_sha256']},
                        'owner_code':e['owner_code_raw']})
    return sources,len(events)
