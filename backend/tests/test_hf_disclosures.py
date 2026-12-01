from datetime import date,datetime
import gzip,json
import httpx
import pytest
from fastapi.testclient import TestClient
from app import main
from app.hf_disclosures import (PINNED_REVISION,as_of_day,canonical,digest,download,event_versions_at,install_catalog,make_catalog)


def fixture_catalog():
    filings=[];raw=[];events=[]
    for version,doc,day,amount in [(1,'20000001',4,1001),(2,'20000002',8,15001)]:
        available=datetime(2025,1,day,20)
        filings.append({'chamber':'house','docId':doc,'filingDate':date(2025,1,day),'availableAt':available,
                        'extractedRows':1,'extractionStatus':'ok','identitySource':'legislators','stateDistrict':'NY01',
                        'rawSha256':'a'*64,'availabilitySource':'house_fd_index_filing_date'})
        url=f'https://disclosures-clerk.house.gov/public_disc/ptr-pdfs/2025/{doc}.pdf'
        raw.append({'chamber':'house','docId':doc,'rowIndex':0,'sourceUrl':url,'rawSha256':'a'*64,'filingDate':date(2025,1,day),
                    'notificationDate':None,'ownerCodeRaw':None})
        events.append({'eventId':'house:20000001:0','version':version,'chamber':'house','memberId':'E000001','identitySource':'legislators',
                       'sourceDocId':doc,'sourceRowIndex':0,'sourceUrl':url,'sourceTransactionId':None,'contributorRowIds':json.dumps([doc+':0']),
                       'firstAvailableAt':datetime(2025,1,4,20),'availableAt':available,'supersededAt':datetime(2025,1,8,20) if version==1 else None,
                       'displayName':'Alex Example','filerFirst':'Alex','filerLast':'Example','owner':'not_indicated','action':'purchase',
                       'transactionDate':date(2025,1,2),'assetDescription':'Example Stock','ticker':None,'assetTypeCode':'ST',
                       'amountLow':amount,'amountHigh':None})
    tables={'political_filings':filings,'political_trades':raw,'political_trade_events':events}
    provenance={'revision':PINNED_REVISION,'downloaded_at':'2026-11-30T00:00:00+00:00','upstream_generated_at':'2026-11-30T16:00:00Z'}
    return tables,provenance


def test_availability_boundaries_preserve_earlier_values_and_unknowns():
    tables,p=fixture_catalog();catalog=make_catalog(tables,p,{})
    old=event_versions_at(catalog['events'],'2025-01-08T19:59:59Z')[0]
    new=event_versions_at(catalog['events'],'2025-01-08T20:00:00Z')[0]
    assert old['version']==1 and old['amount_min_usd']==1001
    assert new['version']==2 and new['amount_min_usd']==15001
    assert old['amount_max_usd'] is None and old['owner']=='not_indicated'
    assert old['source_row_index']==0 and old['source_transaction_id'] is None
    assert event_versions_at(catalog['events'],'2025-01-01T23:59:59Z')==[]
    assert as_of_day('2025-07-01').startswith('2025-07-02T03:59:59.')
    assert as_of_day('2025-01-01').startswith('2025-01-02T04:59:59.')


def test_joins_and_version_chains_fail_instead_of_multiplying_events():
    tables,p=fixture_catalog();tables['political_trade_events'].append(dict(tables['political_trade_events'][0]))
    with pytest.raises(ValueError,match='Duplicate event'):make_catalog(tables,p,{})
    tables,p=fixture_catalog();tables['political_trade_events'][0]['supersededAt']=None
    with pytest.raises(ValueError,match='boundary mismatch'):make_catalog(tables,p,{})
    tables,p=fixture_catalog();tables['political_filings'][0]['extractedRows']=2
    with pytest.raises(ValueError,match='row-count mismatch'):make_catalog(tables,p,{})


def test_corrupt_download_does_not_replace_a_verified_local_file(tmp_path,monkeypatch):
    from app import hf_disclosures
    monkeypatch.setattr(hf_disclosures,'has_room',lambda *args:True)
    target=tmp_path/'test.parquet';target.write_bytes(b'old')
    with httpx.Client(transport=httpx.MockTransport(lambda request:httpx.Response(200,content=b'wrong'))) as client:
        with pytest.raises(ValueError):download(client,'https://example.org/file',target,5,digest(b'valid'))
    assert target.read_bytes()==b'old'
    with httpx.Client(transport=httpx.MockTransport(lambda request:httpx.Response(200,content=b'valid'))) as client:
        assert download(client,'https://example.org/file',target,5,digest(b'valid'))==b'valid'


def test_event_api_exports_versions_and_score_references_without_false_printed_row(monkeypatch,tmp_path):
    tables,p=fixture_catalog();catalog=make_catalog(tables,p,{})
    path=tmp_path/'catalog.json.gz';path.write_bytes(gzip.compress(canonical(catalog)))
    monkeypatch.setattr(main,'HF_SNAPSHOT',path)
    with TestClient(main.app) as client:
        first=client.get('/api/events?as_of=2025-01-05').json()
        assert first['total']==first['members']==1 and first['entries'][0]['version']==1
        second=client.get('/api/events?as_of=2025-01-09').json()
        assert second['total']==1 and second['entries'][0]['version']==2
        assert client.get('/api/events?search=missing').json()['entries']==[]
        assert client.get('/api/events?member=wrong').json()['total']==0
        assert client.get('/api/events?as_of=2099-01-01').status_code==422
        assert len(client.get('/api/events/house:20000001:0/versions').json()['versions'])==2
        score=client.get('/api/events/house:20000001:0/score?as_of=2025-01-05').json()
        assert score['reference']['row'] is None and score['reference']['source_row_index']==0
        assert score['checks'][1]['available'] is False
        csv=client.get('/api/events/export?as_of=2025-01-05').text
        assert 'dataset_revision' in csv and PINNED_REVISION in csv and '1001' in csv
        assert client.get('/api/events?sort=priority&as_of=2025-01-05').json()['entries'][0]['suspicious_factor']==score['score']


def test_event_thread_handoff_pins_version_and_revision_and_preserves_unknowns(monkeypatch,tmp_path):
    from uuid import uuid4
    from app import thread_research
    from app.argus_storage import decode_packet
    from app.db import connect
    tables,p=fixture_catalog();catalog=make_catalog(tables,p,{})
    path=tmp_path/'catalog.json.gz';path.write_bytes(gzip.compress(canonical(catalog)))
    monkeypatch.setattr(main,'HF_SNAPSHOT',path)
    monkeypatch.setattr(thread_research.ResearchWorker,'run',lambda self:None)
    monkeypatch.setattr(thread_research.argus,'installed_models',lambda:[])
    with TestClient(main.app) as client:
        body={'id':str(uuid4()),'topic':'Review the Example Stock disclosure sequence','event_id':'house:20000001:0','event_as_of':'2025-01-05','online':False}
        assert client.post('/api/thread/research',json={**body,'event_as_of':'2025-01-01'}).status_code==422
        assert client.post('/api/thread/research',json=body).status_code==202
        with connect(main.app.state.argus_jobs.path) as db:
            saved=decode_packet(db.execute('SELECT request FROM thread_research WHERE id=?',(body['id'],)).fetchone()['request'])
        assert saved['event_revision']==PINNED_REVISION
        sources,total=thread_research.gather_local(thread_research.ResearchRequest.model_validate(saved),main.app.state.argus_jobs)
        assert total==1 and sources[0]['event_reference']['version']==1
        assert 'not disclosed' in sources[0]['excerpt'] and 'filing' not in sources[0]
        assert main.app.state.thread_research.process()
        result=client.get('/api/thread/research/'+body['id']).json()
        assert result['status']=='completed',result
        assert result['report']['event_context']['as_of']=='2025-01-05'
        assert result['report']['sources'][0]['event_reference']['version']==1
        # A queued run cannot silently switch to a different dataset revision on restart.
        changed={**body,'id':str(uuid4())};client.post('/api/thread/research',json=changed)
        main.app.state.argus_jobs.event_catalog['provenance']['revision']='b'*40
        main.app.state.thread_research.process()
        assert client.get('/api/thread/research/'+changed['id']).json()['status']=='failed'


def test_corrections_outside_sample_years_keep_their_original_source_rows():
    tables,p=fixture_catalog()
    later=datetime(2026,1,8,20)
    tables['political_trade_events'][0]['supersededAt']=later
    tables['political_trade_events'][1]['availableAt']=later
    tables['political_filings'][1]['filingDate']=date(2026,1,8)
    tables['political_filings'][1]['availableAt']=later
    tables['political_trades'][1]['filingDate']=date(2026,1,8)
    for row,field in [(tables['political_trades'][1],'sourceUrl'),(tables['political_trade_events'][1],'sourceUrl')]:
        row[field]=row[field].replace('/2025/','/2026/')
    c=make_catalog(tables,p,{})
    assert c['coverage']['filings']==c['coverage']['raw_rows']==1
    assert c['coverage']['event_versions']==2 and c['coverage']['event_ids']==1
    assert c['version_source_rows'][0]['docId']=='20000002'
    assert c['version_source_filings'][0]['filingDate']=='2026-01-08'
    assert event_versions_at(c['events'],as_of_day('2025-12-31'))[0]['version']==1


def test_separate_events_in_one_pdf_are_not_conflicting_versions_and_asof_is_not_trade_year():
    from copy import deepcopy
    from app.event_research import research_sources
    from app.thread_verification import reconcile_sources,verify_case
    from app.thread_synthesis import source_spans
    tables,p=fixture_catalog();c=make_catalog(tables,p,{})
    for e in c['events']:e['amount_max_usd']=50000
    first=c['events'][0];second=deepcopy(first)
    second.update(event_id='house:20000001:1',source_row_index=1,action='sale',trade_date='2024-12-15')
    c['events'].append(second)
    sources,_=research_sources(c,first['event_id'],'2025-01-05')
    sources=[dict(s,id=i) for i,s in enumerate(sources,1)]
    assert len(sources)==2
    assert reconcile_sources(sources)=={'contradictions':[],'corrections':[]}
    assert not any(x['title']=='Compare changed text at the same source URL' for x in verify_case('Example Stock',sources,{})['evidence_checks'])
    spans=source_spans('Review Example Stock as of 2025-01-05',sources)
    assert {'2024-12-15','2025-01-02'}<={s.event_date for s in spans}
    # Explicitly requesting a trade year still filters the dated evidence.
    assert '2024-12-15' not in {s.event_date for s in source_spans('Review Example Stock trades in 2025',sources)}


def test_same_event_versions_are_corrections_rather_than_different_trades():
    from app.event_research import research_sources
    from app.thread_verification import reconcile_sources
    tables,p=fixture_catalog();c=make_catalog(tables,p,{})
    for e in c['events']:e['amount_max_usd']=50000
    old=research_sources(c,'house:20000001:0','2025-01-05')[0][0]
    new=research_sources(c,'house:20000001:0','2025-01-09')[0][0]
    history=reconcile_sources([dict(old,id=1),dict(new,id=2)])
    assert history['contradictions']==[]
    assert history['corrections'] and history['corrections'][0]['superseded_sources']==[1]
    assert history['corrections'][0]['current_sources']==[2]
