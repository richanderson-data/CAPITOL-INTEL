"""Cross-section contracts against the installed five-year release, in a temporary research store."""
from uuid import uuid4

from fastapi.testclient import TestClient

from app import argus, argus_jobs, laboratory, main, thread_discovery, thread_research
from app.backfill import ARCHIVE


def offline_release(monkeypatch):
    monkeypatch.setattr(main, 'HISTORICAL_ARCHIVE', ARCHIVE)
    for worker in (argus_jobs.ReviewWorker, laboratory.LabWorker,
                   thread_discovery.DiscoveryWorker, thread_research.ResearchWorker):
        monkeypatch.setattr(worker, 'run', lambda self: None)
    monkeypatch.setattr(argus, 'installed_models', lambda: [])
    def unexpected(*args, **kwargs):
        raise AssertionError('The offline workflow must not call a public provider or Ollama')
    monkeypatch.setattr(argus, 'ollama_request', unexpected)
    monkeypatch.setattr(thread_research.argus_web, 'search', unexpected)


def assert_traceable(report, board, rows):
    pins={pin['id']:pin for pin in board['pins']}
    assert len(pins)==len(board['pins'])
    edges={(edge['source'],edge['target']) for edge in board['connections']}
    assert all(a in pins and b in pins for a,b in edges)
    sources={source['id']:source for source in report['sources']}
    for source in sources.values():
        assert pins[source['pin_id']]['url']==source['url']
        if reference:=source.get('filing'):
            original=rows[(reference['filing_id'],reference['row'])]
            assert source['url']==original['source_url']
            assert reference['sha256']==original['source_sha256']
    for claim in report['narrative']['claims']:
        assert claim['sources']
        assert all(key in sources for key in claim['sources'])
        assert all((claim['pin_id'],sources[key]['pin_id']) in edges for key in claim['sources'])


def test_five_year_answer_case_update_activity_and_restart(monkeypatch):
    offline_release(monkeypatch)
    case_id=str(uuid4())
    question='Which stocks were most traded by House members in 2025?'
    with TestClient(main.app) as client:
        overview=client.get('/api/overview').json()
        vault=client.get('/api/vault').json()
        assert overview['indexed_filings']==len(vault['records'])==2730
        rows={(r['filing_id'],r['row_number']):r for r in client.get('/api/transactions').json()}
        assert len(rows)==overview['transaction_count']
        response=client.post('/api/argus/ask',json={'question':question,'save':True,'use_web':False})
        assert response.status_code==200,response.text
        answer=response.json()
        assert answer['status']=='answered' and answer['model'] is None
        note_id=answer['saved_id']
        saved=client.get(f'/api/argus/log/{note_id}').json()
        assert saved['answer']=={key:value for key,value in answer.items() if key!='saved_id'}
        row=answer['records'][0]
        assert rows[(row['filing_id'],row['row_number'])]['asset_name']==row['asset_name']
        payload={'id':case_id,'topic':f"Review the reported {row['asset_name']} trade sequence",'online':False,
                 'note':note_id,'filing':row['filing_id'],'row':row['row_number']}
        assert client.patch('/api/agent-control',json={'paused':True}).status_code==200
        assert client.post('/api/thread/research',json=payload).status_code==202
        assert client.post('/api/thread/research',json=payload).json()['id']==case_id
        assert not main.app.state.thread_research.process()
        assert client.get(f'/api/thread/research/{case_id}').json()['status']=='queued'
        assert client.patch('/api/agent-control',json={'paused':False}).status_code==200
        assert main.app.state.thread_research.process()
        case=client.get(f'/api/thread/research/{case_id}').json()
        assert case['status']=='completed',case
        board=client.get(f'/api/thread/{case_id}').json()
        assert_traceable(case['report'],board,rows)
        assert [n['id'] for n in case['answer_origins']]==[note_id]
        assert client.get(f'/api/argus/log/{note_id}').json()['related_cases'][0]['board_id']==case_id
        activity=client.get('/api/agent-control').json()
        assert next(job for job in activity['jobs'] if job['id']==case_id)['href']==f'#thread?case={case_id}'
        update=client.post(f'/api/thread/research/{case_id}/refresh').json()
        assert main.app.state.thread_research.process()
        updated=client.get(f"/api/thread/research/{update['id']}").json()
        assert updated['status']=='completed',updated
        assert [n['id'] for n in updated['answer_origins']]==[note_id]
        assert_traceable(updated['report'],client.get(f"/api/thread/{update['id']}").json(),rows)
        assert client.get(f'/api/thread/research/{case_id}').json()['report']==case['report']
        latest=client.get('/api/thread/discovery').json()['boards']
        assert case_id not in {b['id'] for b in latest}
        assert update['id'] in {b['id'] for b in latest}
    with TestClient(main.app) as restarted:
        assert restarted.get(f'/api/argus/log/{note_id}').json()['answer']==saved['answer']
        assert restarted.get(f'/api/thread/{case_id}').json()==board
        linked=restarted.get(f'/api/argus/log/{note_id}').json()['related_cases']
        assert len(linked)==1 and linked[0]['board_id']==update['id']
        assert restarted.get('/api/agent-control').json()['paused'] is False


def test_missing_evidence_stops_without_creating_a_case(monkeypatch):
    offline_release(monkeypatch)
    with TestClient(main.app) as client:
        key=str(uuid4())
        missing=str(uuid4())
        response=client.post('/api/thread/research',json={'id':key,'topic':'Review missing saved research evidence','note':missing,'online':False})
        assert response.status_code==202
        assert main.app.state.thread_research.process()
        failed=client.get(f'/api/thread/research/{key}').json()
        assert failed['status']=='failed' and failed['board_id'] is None and failed['report'] is None
        assert 'unavailable' in failed['error']
        assert client.get(f'/api/thread/{key}').status_code==404
        activity=client.get('/api/agent-control').json()
        job=next(job for job in activity['jobs'] if job['id']==key)
        assert job['status']=='failed' and 'unavailable' in job['error']
