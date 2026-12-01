"""Pinned Hugging Face downloads and immutable, source-preserving event snapshots."""
from argparse import ArgumentParser
from datetime import date,datetime,timezone
from pathlib import Path,PurePosixPath
from tempfile import TemporaryDirectory
import gzip,hashlib,json,re

import httpx

from .argus_storage import has_room
from .db import DATA_DIR

DATASET='austin-starks/congressional-stock-trades'
PINNED_REVISION='687f8d7367a2866219285fa6206ea891b93dcef6'
TABLES=('political_filings','political_trades','political_trade_events')
CACHE=DATA_DIR/'huggingface'
SNAPSHOT=DATA_DIR/'snapshots'/'hf-house-2021-2025.json.gz'
BASE=f'https://huggingface.co/datasets/{DATASET}/resolve/'


def canonical(value):
    return json.dumps(value,sort_keys=True,separators=(',',':'),ensure_ascii=False,default=lambda v:v.isoformat()).encode()


def digest(value):return hashlib.sha256(value).hexdigest()


def download(client,url,path,expected_size=None,expected_sha=None):
    if path.is_file():
        value=path.read_bytes()
        if expected_size is not None and len(value)==expected_size and digest(value)==expected_sha:return value
    # Staging is on the same filesystem; an interrupted transfer cannot replace a good file.
    with client.stream('GET',url) as response:
        response.raise_for_status();parts=[];size=0
        limit=expected_size if expected_size is not None else 4_000_000
        for chunk in response.iter_bytes():
            size+=len(chunk)
            if size>limit:raise ValueError('Downloaded file exceeds its expected byte size')
            parts.append(chunk)
    value=b''.join(parts)
    if expected_size is not None and (len(value)!=expected_size or digest(value)!=expected_sha):
        raise ValueError('Downloaded dataset file failed its size or SHA-256 check')
    if not has_room(DATA_DIR/'argus-jobs.sqlite3',len(value)):raise ValueError('The shared data budget is full')
    path.parent.mkdir(parents=True,exist_ok=True)
    temporary=path.with_name(path.name+'.partial');temporary.write_bytes(value);temporary.replace(path)
    return value


def fetch_snapshot(revision=PINNED_REVISION,cache=CACHE,offline=False):
    if not re.fullmatch('[0-9a-f]{40}',revision):raise ValueError('Use a pinned 40-character dataset commit')
    root=cache/revision
    with httpx.Client(timeout=httpx.Timeout(45,connect=10),follow_redirects=True,trust_env=False) as client:
        def fetch(name,size=None,sha=None):
            path=root/name
            if offline:
                value=path.read_bytes()
                if size is not None and (len(value)!=size or digest(value)!=sha):raise ValueError('Cached file fingerprint differs from the pinned manifest')
                return value
            return download(client,BASE+revision+'/'+name,path,size,sha)
        manifest_bytes=fetch('snapshot.json');manifest=json.loads(manifest_bytes)
        if offline:
            record=json.loads((root/'download-record.json').read_bytes())
            if record.get('revision')!=revision or record.get('snapshot_sha256')!=digest(manifest_bytes):
                raise ValueError('Cached manifest differs from the recorded pinned download')
        if manifest.get('dataset')!=DATASET or manifest.get('schemaVersion')!=2:raise ValueError('Unexpected dataset manifest')
        selected=[];tables={}
        import pyarrow.parquet as pq
        for table in TABLES:
            records=[]
            for group in manifest['tables'][table]['manifests']:
                for item in group['files']:
                    name=item['publicPath'];parts=PurePosixPath(name).parts
                    if len(parts)!=3 or parts[:2]!=('data',table) or not re.fullmatch(r'\d{4}-\d{5}-of-\d{5}\.parquet',parts[2]):raise ValueError('Unsafe dataset file path')
                    if not isinstance(item['size'],int) or not 0<item['size']<=64_000_000 or not re.fullmatch('[0-9a-f]{64}',item['sha256']):raise ValueError('Invalid file manifest')
                    fetch(name,item['size'],item['sha256'])
                    parquet=pq.ParquetFile(root/name)
                    records.extend(parquet.read().to_pylist())
                    selected.append({'path':name,'bytes':item['size'],'sha256':item['sha256'],'rows':parquet.metadata.num_rows})
            if len(records)!=manifest['tables'][table]['rows']:raise ValueError(f'{table} row count differs from the manifest')
            tables[table]=records
        notices={name:fetch(name).decode() for name in ['LICENSE_DATA.md','METHODOLOGY.md']}
    provenance={'dataset':DATASET,'revision':revision,'snapshot_sha256':digest(manifest_bytes),'downloaded_at':datetime.now(timezone.utc).isoformat(),
                'upstream_generated_at':manifest['generatedAt'],'source_checked_at':manifest.get('lastSourceCheckAt'),'files':selected,
                'identity':manifest.get('identity'),'upstream_audit':manifest.get('audit'),'upstream_totals':manifest.get('totals')}
    if not offline:(root/'download-record.json').write_bytes(canonical(provenance))
    elif (root/'download-record.json').exists():provenance=json.loads((root/'download-record.json').read_bytes())
    return tables,provenance,notices


def main():
    parser=ArgumentParser(description=__doc__);parser.add_argument('--revision',default=PINNED_REVISION);parser.add_argument('--offline',action='store_true')
    args=parser.parse_args();tables,provenance,notices=fetch_snapshot(args.revision,offline=args.offline)
    for name,rows in tables.items():print(name,len(rows),'rows; fields:',list(rows[0]) if rows else [])
    catalog=make_catalog(tables,provenance,notices)
    fingerprint=install_catalog(catalog)
    print('Verified snapshot',provenance['revision'],fingerprint)
    print(json.dumps(catalog['coverage'],indent=2))




def utc(value):
    if value is None:return None
    if isinstance(value,str):value=datetime.fromisoformat(value.replace('Z','+00:00'))
    return (value.replace(tzinfo=timezone.utc) if value.tzinfo is None else value.astimezone(timezone.utc)).isoformat()


def as_of_day(value):
    from datetime import time
    from zoneinfo import ZoneInfo
    return datetime.combine(date.fromisoformat(value),time.max,tzinfo=ZoneInfo('America/New_York')).astimezone(timezone.utc).isoformat()


def event_versions_at(events,cutoff):
    """Choose the version knowable at cutoff, not the most recent correction today."""
    cutoff=utc(cutoff)
    selected={}
    for event in events:
        if event['available_at']<=cutoff and (not event['superseded_at'] or event['superseded_at']>cutoff):
            if event['event_id'] in selected:raise ValueError('Overlapping active versions of an event')
            selected[event['event_id']]=event
    return list(selected.values())


def make_catalog(tables,provenance,notices,start=2021,end=2025):
    from collections import Counter,defaultdict
    from zoneinfo import ZoneInfo
    if not 2000<=start<=end<=2100 or end-start>9:raise ValueError('Choose one to ten filing years')
    filings={(r['chamber'],r['docId']):r for r in tables['political_filings']}
    if len(filings)!=len(tables['political_filings']):raise ValueError('Duplicate document keys')
    raw={(r['chamber'],r['docId'],r['rowIndex']):r for r in tables['political_trades']}
    if len(raw)!=len(tables['political_trades']):raise ValueError('Duplicate source-row keys')
    raw_counts=Counter((r['chamber'],r['docId']) for r in tables['political_trades'])
    for key,filing in filings.items():
        if raw_counts[key]!=(filing.get('extractedRows') or 0):raise ValueError('Filing/transaction join row-count mismatch')
    source_ids={r['eventId'] for r in tables['political_trade_events'] if r['chamber']=='house' and
                start<=datetime.fromisoformat(utc(r['firstAvailableAt'])).astimezone(ZoneInfo('America/New_York')).year<=end}
    events=[];versions=set();groups=defaultdict(list);quality=Counter()
    for r in tables['political_trade_events']:
        if r['eventId'] not in source_ids:continue
        if r['chamber']!='house' or not r.get('memberId') or r.get('identitySource') not in {'legislators','override'}:
            quality['Unresolved or non-member event']+=1;continue
        v=(r['eventId'],r['version'])
        if v in versions:raise ValueError('Duplicate event/version key')
        versions.add(v)
        original=raw.get(('house',r['sourceDocId'],r['sourceRowIndex']))
        filing=filings.get(('house',r['sourceDocId']))
        if not original or not filing:raise ValueError('Event source-row reference is missing')
        url=r['sourceUrl']
        if not re.fullmatch(r'https://disclosures-clerk\.house\.gov/public_disc/ptr-pdfs/\d{4}/\d{1,16}\.pdf',url) or not url.endswith('/'+r['sourceDocId']+'.pdf'):
            raise ValueError('Unverified House source URL')
        fingerprint=filing.get('rawSha256')
        if not re.fullmatch('[0-9a-f]{64}',fingerprint or ''):raise ValueError('Missing original document fingerprint')
        if r['sourceUrl']!=original['sourceUrl'] or original['rawSha256']!=fingerprint:raise ValueError('Source-document identity mismatch')
        # Version values may intentionally supersede a contributor row, so preserve both rather than overwriting raw rows.
        event={'event_id':r['eventId'],'version':r['version'],'member_id':r['memberId'],'member_name':r['displayName'],
               'filer_name_as_reported':' '.join(filter(None,[r['filerFirst'],r['filerLast']])),'state_district':filing.get('stateDistrict'),
               'chamber':'house','owner':r['owner'],'owner_code_raw':original.get('ownerCodeRaw'),'action':r['action'],
               'partial_sale':r.get('partialSale'),'trade_date':r['transactionDate'].isoformat() if r.get('transactionDate') else None,
               'notification_date':original['notificationDate'].isoformat() if original.get('notificationDate') else None,
               'filing_date':filing['filingDate'].isoformat(),'available_at':utc(r['availableAt']),'first_available_at':utc(r['firstAvailableAt']),
               'superseded_at':utc(r['supersededAt']),'availability_source':filing['availabilitySource'],
               'asset_name':r['assetDescription'],'ticker':r.get('ticker'),'asset_type_code':r.get('assetTypeCode'),
               'asset_type_label':r.get('assetTypeLabel'),'amount_min_usd':r.get('amountLow'),'amount_max_usd':r.get('amountHigh'),
               'filing_id':r['sourceDocId'],'source_row_index':r['sourceRowIndex'],'source_transaction_id':r.get('sourceTransactionId'),
               'source_url':url,'source_sha256':fingerprint,'contributor_row_ids':json.loads(r['contributorRowIds']),
               'identity_source':r['identitySource'],'comment':r.get('comment') or original.get('comment'),'quality_flags':[]}
        if not event['available_at'] or not event['first_available_at'] or event['available_at']<event['first_available_at']:raise ValueError('Invalid event availability')
        if event['superseded_at'] and event['superseded_at']<=event['available_at']:raise ValueError('Nonpositive event validity interval')
        for name,condition in [('Missing ticker',not event['ticker']),('Unspecified ownership',event['owner']=='not_indicated'),
                               ('Missing amount bound',event['amount_min_usd'] is None or event['amount_max_usd'] is None),
                               ('Trade date after filing',event['trade_date'] and event['trade_date']>event['filing_date'])]:
            if condition:event['quality_flags'].append(name);quality[name]+=1
        events.append(event);groups[event['event_id']].append(event)
    for history in groups.values():
        history.sort(key=lambda e:e['version'])
        if [e['version'] for e in history]!=list(range(1,len(history)+1)):raise ValueError('An event version chain is incomplete')
        for left,right in zip(history,history[1:]):
            if left['superseded_at']!=right['available_at']:raise ValueError('Event version boundary mismatch')
    selected_filings=[r for r in tables['political_filings'] if r['chamber']=='house' and start<=r['filingDate'].year<=end]
    selected_raw=[r for r in tables['political_trades'] if r['chamber']=='house' and start<=r['filingDate'].year<=end]
    normalized_raw=json.loads(canonical(selected_raw))
    normalized_filings=json.loads(canonical(selected_filings))
    cutoff=as_of_day(f'{end}-12-31');current=event_versions_at(events,cutoff)
    coverage={'start_year':start,'end_year':end,'chamber':'house','selection':'Events first publicly available in the chosen filing years; every version is retained.',
              'default_as_of':f'{end}-12-31','filings':len(selected_filings),'raw_rows':len(selected_raw),'event_ids':len(groups),'event_versions':len(events),
              'active_events_at_cutoff':len(current),'members':len({e['member_id'] for e in current}),
              'non_member_filings':sum(r.get('identitySource')=='non_member' for r in selected_filings),
              'quality_flags':dict(quality),'filing_extraction_status':dict(Counter(r['extractionStatus'] for r in selected_filings)),
              'downloaded_full_tables_to_preserve_version_chains':True}
    selected_ids={r['docId'] for r in selected_filings}
    version_source_ids={e['filing_id'] for e in events}-selected_ids
    extra_filings=[r for r in tables['political_filings'] if r['chamber']=='house' and r['docId'] in version_source_ids]
    extra_rows=[r for r in tables['political_trades'] if r['chamber']=='house' and r['docId'] in version_source_ids]
    result={'version_source_filings':json.loads(canonical(extra_filings)),'version_source_rows':json.loads(canonical(extra_rows)), 'schema':1,'provenance':provenance,'coverage':coverage,'events':events,'raw_rows':normalized_raw,'filings':normalized_filings,
            'notices':notices,'availability_note':'Timestamps use the publisher’s filing-derived public-availability assumption, not observed intraday posting times. Naive Parquet timestamps are interpreted as UTC as documented by the source.'}
    return result


def install_catalog(catalog,path=SNAPSHOT):
    payload=gzip.compress(canonical(catalog),mtime=0)
    if not has_room(DATA_DIR/'argus-jobs.sqlite3',len(payload)):raise ValueError('The shared data budget is full')
    path.parent.mkdir(parents=True,exist_ok=True)
    tmp=path.with_name(path.name+'.partial');tmp.write_bytes(payload);tmp.replace(path)
    return digest(payload)


def load_catalog(path=SNAPSHOT):
    if not path.is_file():return None
    value=json.loads(gzip.decompress(path.read_bytes()))
    if value.get('schema')!=1 or not re.fullmatch('[0-9a-f]{40}',value.get('provenance',{}).get('revision','')):raise ValueError('Invalid event snapshot')
    event_versions_at(value['events'],as_of_day(value['coverage']['default_as_of']))
    return value


if __name__=='__main__':main()
