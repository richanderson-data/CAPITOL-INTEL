#!/usr/bin/env python3
"""Reproducible source-field audit and heuristic sensitivity; no tuning on held-out files."""
from collections import Counter,defaultdict
from datetime import datetime,timezone
import gzip,hashlib,json,re,sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'backend'))
from app.hf_disclosures import load_catalog,as_of_day,event_versions_at,SNAPSHOT
from app.event_research import event_rows_for_scoring
from app.review_priority import build_index,key
ROOT=Path(__file__).resolve().parents[1]


def stable(value):return hashlib.sha256(('capitol-source-audit-v1:'+value).encode()).hexdigest()


def source_sample(catalog):
    by_doc=defaultdict(list)
    for row in catalog['raw_rows']:by_doc[row['docId']].append(row)
    strata=defaultdict(list)
    for f in catalog['filings']:
        rows=by_doc[f['docId']]
        flags=set()
        if any(r['filingStatus']=='Amended' for r in rows):flags.add('amendment')
        if any(not r['printedTicker'] for r in rows):flags.add('missing_ticker')
        if any(not r['ownerCodeRaw'] for r in rows):flags.add('missing_owner')
        if any(r['amountHigh'] is None or r['amountLow'] is None for r in rows):flags.add('missing_amount')
        flags.add(f['filingDate'][:4])
        for flag in flags:strata[flag].append(f)
    chosen={}
    for stratum,files in sorted(strata.items()):
        for i,f in enumerate(sorted(files,key=lambda f:stable(f['docId']))[:4]):
            # Entire source PDF stays on one side, even if it belongs to multiple strata.
            item=chosen.setdefault(f['docId'],{'filing':f,'strata':[],'split':'development' if int(stable(f['docId'])[-1],16)<8 else 'held_out'})
            item['strata'].append(stratum)
    return sorted(chosen.values(),key=lambda i:(i['split'],i['filing']['docId'])),by_doc


def source_key(r):
    asset=' '.join(r['assetDescription'].casefold().split())
    ticker=r['printedTicker']
    if ticker:asset=re.sub(r'\s*\('+re.escape(ticker.casefold())+r'\)$','',asset)
    return (asset,r['assetTypeCode'],ticker,r['action'],r['transactionDate'],r['notificationDate'],r['ownerCodeRaw'],r['amountLow'],r['amountHigh'])


def parser_key(r):
    return (' '.join(r['asset_name'].casefold().split()),r['asset_type_code'],r['ticker'],r['action'].lower(),r['trade_date'],r['notification_date'],r['owner_code'],r['amount_min_usd'],r['amount_max_usd'])


def audit_sources(catalog):
    from pypdf import PdfReader
    from app.parser import parse_house_ptr_text,normalize_house_ptr_layout,ParseError
    selected,by_doc=source_sample(catalog);results=[]
    for item in selected:
        f=item['filing'];doc=f['docId'];year=f['sourceUrl'].split('/')[-2];path=ROOT/'data'/'raw'/f'house-{year}-{doc}.pdf'
        record={'filing_id':doc,'split':item['split'],'strata':item['strata'],'source_url':f['sourceUrl'],'source_sha256':f['rawSha256'],'upstream_rows':len(by_doc[doc])}
        if not path.is_file():record['status']='original_not_cached';results.append(record);continue
        if hashlib.sha256(path.read_bytes()).hexdigest()!=f['rawSha256']:
            record['status']='fingerprint_mismatch';results.append(record);continue
        record['fingerprint_verified']=True
        try:
            reader=PdfReader(path);plain='\n'.join(p.extract_text() or '' for p in reader.pages)
            kwargs=dict(source_url=f['sourceUrl'],source_sha256=f['rawSha256'],raw_filename=path.name)
            try:parsed=parse_house_ptr_text(plain,**kwargs)
            except (ParseError,ValueError):
                layout='\n'.join(p.extract_text(extraction_mode='layout') or '' for p in reader.pages)
                parsed=parse_house_ptr_text(normalize_house_ptr_layout(layout),**kwargs)
            left=Counter(source_key(r) for r in by_doc[doc]);right=Counter(parser_key(r.to_dict()) for r in parsed.transactions)
            matches=sum((left&right).values());denom=max(sum(left.values()),sum(right.values()))
            record.update(status='exact_field_agreement' if left==right else 'field_disagreement',parser_rows=len(parsed.transactions),exact_rows=matches,
                          compared_rows=denom,unmatched_upstream=[{'fields':list(k),'count':n} for k,n in (left-right).items()],
                          unmatched_parser=[{'fields':list(k),'count':n} for k,n in (right-left).items()])
        except (ParseError,ValueError) as error:record.update(status='unsupported_independent_parser',detail=str(error)[:240])
        results.append(record)
    splits={}
    for split in ('development','held_out'):
        group=[r for r in results if r['split']==split];supported=[r for r in group if 'exact_rows' in r]
        total=sum(r['compared_rows'] for r in supported);correct=sum(r['exact_rows'] for r in supported)
        splits[split]={'files':len(group),'statuses':dict(Counter(r['status'] for r in group)),
                       'exact_nine_field_rows':correct,'compared_rows':total,'agreement_fraction':correct/total if total else None}
    return {'selection':'Fixed SHA-256 seed, up to four PDFs per year/edge-case stratum; whole-PDF hash split. No held-out-driven tuning.',
            'comparison_fields':['asset_description_without_terminal_printed_ticker','asset_code','printed_ticker','action','trade_date','notification_date','owner_code_raw','amount_low','amount_high'],
            'matching':'Multiset equality within the same fingerprint-verified PDF; never infer printed row ID from zero-based source index.',
            'limits':'Agreement with an independent strict text parser is not ground truth. Unsupported layouts, missing originals, ambiguous formatting and source errors remain unresolved; no automatic acceptance of upstream model extraction.',
            'splits':splits,'files':results}


def sensitivity(catalog):
    events=event_versions_at(catalog['events'],as_of_day(catalog['coverage']['default_as_of']));rows,entries=event_rows_for_scoring(events)
    configs=[('production',{}),('earlier_interval',{'delay_threshold':45}),('later_interval',{'delay_threshold':90}),
             ('short_patterns',{'reverse_window':15,'range_window':60}),('long_patterns',{'reverse_window':60,'range_window':180}),
             ('range_2x',{'range_multiple':2}),('range_8x',{'range_multiple':8}),('equaler_weights',{'weights':(40,30,30)}),
             ('interval_only',{'weights':(100,0,0)})]
    reports=[];base=None;base_scores=None
    for label,config in configs:
        scores=build_index(rows,entries,**config);eligible=[(r['_event_id'],scores[key(r)]['score']) for r in rows if scores[key(r)]['score'] is not None]
        ordered=sorted(eligible,key=lambda p:(-p[1],p[0]));top={e for e,s in ordered[:100]};values=dict(eligible)
        if base is None:base=top;base_scores=values
        reports.append({'configuration':label,'parameters':config,'scored':len(eligible),'unscored':len(rows)-len(eligible),
                        'nonzero':sum(s>0 for _,s in eligible),'at_least_50':sum(s>=50 for _,s in eligible),
                        'top_100_overlap_with_production':len(top&base)/100,'changed_scores':sum(s!=base_scores[e] for e,s in eligible),
                        'top_event_ids':[e for e,s in ordered[:10]]})
    return {'meaning':'Sensitivity to predeclared arbitrary research-priority settings, including a timing-only baseline. Ties use event ID. This assesses stability, not accuracy at detecting wrongdoing; no adjudicated-case labels exist and no weights were fitted.',
            'as_of':catalog['coverage']['default_as_of'],'results':reports}


def main():
    catalog=load_catalog();report={'schema':1,'generated_at':datetime.now(timezone.utc).isoformat(),'dataset_revision':catalog['provenance']['revision'],
        'snapshot_sha256':hashlib.sha256(SNAPSHOT.read_bytes()).hexdigest(),'source_audit':audit_sources(catalog),'score_sensitivity':sensitivity(catalog)}
    target=ROOT/'docs'/'validation-results.json';target.write_text(json.dumps(report,indent=2)+'\n')
    print(json.dumps({'source_audit':report['source_audit']['splits'],'sensitivity':report['score_sensitivity']['results']},indent=2))
if __name__=='__main__':main()
