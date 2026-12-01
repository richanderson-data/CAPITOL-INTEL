from types import SimpleNamespace
from uuid import uuid4
from fastapi import FastAPI
from fastapi.testclient import TestClient
from app.argus_log import init_log, router
from app.argus_storage import encode_packet
from app.db import connect
from app.saved_research import cases_for_answer, answers_for_case


def setup(tmp_path):
    path=tmp_path/'saved.sqlite3'
    init_log(path)
    app=FastAPI()
    app.state.argus_jobs=SimpleNamespace(path=path,archive_sha256='current')
    app.include_router(router)
    return path,TestClient(app)


def insert(db,question,summary,date,archive='current'):
    key=str(uuid4())
    db.execute('INSERT INTO argus_research_log VALUES (?,?,?,?,?,?,?)',(key,question,summary,date,archive,1,encode_packet({'summary':summary,'records':[]})))
    return key


def test_saved_questions_keep_original_versions_and_literal_search(tmp_path):
    path,client=setup(tmp_path)
    with connect(path) as db:
        old=insert(db,'Who bought shares?','Earlier finding 50% with under_score','2025-01-01','old')
        latest=insert(db,'who bought shares?','New finding','2025-02-01')
        insert(db,'Another topic','Not matching','2025-03-01')
    result=client.get('/api/argus/log',params={'group_questions':True,'q':'50% under_score'}).json()
    assert result['total']==1
    assert result['entries'][0]['id']==latest
    assert result['entries'][0]['version_count']==2
    original=client.get(f'/api/argus/log/{old}').json()
    assert original['answer']['summary']=='Earlier finding 50% with under_score'
    assert original['latest_id']==latest
    assert [v['id'] for v in original['versions']]==[latest,old]
    assert original['current_archive'] is False
    assert client.get('/api/argus/log',params={'q':'%'}).json()['total']==1
    assert client.get('/api/argus/log',params={'q':'_'}).json()['total']==1
    assert client.get(f'/api/argus/log/{uuid4()}').status_code==404
    assert client.get('/api/argus/log',params={'q':'x'*201}).status_code==422


def test_saved_answer_pagination_does_not_hide_older_results(tmp_path):
    path,client=setup(tmp_path)
    with connect(path) as db:
        for i in range(23): insert(db,f'Question {i}','Evidence','2025-01-01')
    first=client.get('/api/argus/log?group_questions=true').json()
    second=client.get('/api/argus/log?group_questions=true&offset=20').json()
    assert first['total']==second['total']==23
    assert first['has_more'] is True and second['has_more'] is False
    assert len(first['entries'])==20 and len(second['entries'])==3
    assert not ({e['id'] for e in first['entries']} & {e['id'] for e in second['entries']})


def test_case_family_retains_answer_origin_across_updates(tmp_path):
    path,_=setup(tmp_path)
    with connect(path) as db:
        note=insert(db,'Original research','Evidence','2025-01-01')
        db.execute('CREATE TABLE thread_research(id TEXT, topic TEXT,status TEXT,board_id TEXT,created_at TEXT,request BLOB)')
        db.execute('CREATE TABLE thread_versions(root_id TEXT,case_id TEXT)')
        for key,status,board,date,packet in [('root','completed','board-1','2025-01-01',{'note':note}),('updated','completed','board-2','2025-02-01',{}),('pending','running',None,'2025-03-01',{})]:
            db.execute('INSERT INTO thread_research VALUES(?,?,?,?,?,?)',(key,'Case topic',status,board,date,encode_packet(packet)))
            db.execute('INSERT INTO thread_versions VALUES(?,?)',('root',key))
        db.execute('INSERT INTO thread_research VALUES(?,?,?,?,?,?)',('unrelated','Other case','completed','other-board','2025-04-01',encode_packet({})))
        result=cases_for_answer(db,note)
        assert len(result)==1
        assert result[0]['job_id']=='pending' and result[0]['status']=='running'
        assert result[0]['board_id']=='board-2'
        assert answers_for_case(db,'board-2')[0]['id']==note
        assert answers_for_case(db,'pending')[0]['id']==note
        assert answers_for_case(db,'other-board')==[]
