from concurrent.futures import ThreadPoolExecutor

NORMAL='Pump bearing vibration cavitation maintenance'
DANGER='Emergency stop interlock tripped at the motor'
UNKNOWN='Could you please explain the cafeteria policy today'


def test_health(client):
    assert client.get('/health').json()['status']=='ok'


def test_html(client):
    assert 'Industrial AI Operations' in client.get('/').text


def test_manuals_public_metadata(client):
    r=client.get('/api/manuals')
    assert r.status_code==200
    assert all('text' not in x for x in r.json())


def test_anonymous_submit_denied(client):
    assert client.post('/api/tickets',json={'summary':NORMAL,'asset':'PUMP-101'},headers={'Idempotency-Key':'key-long-enough'}).status_code==401


def test_wrong_writer_key_denied(client):
    assert client.post('/api/tickets',json={'summary':NORMAL,'asset':'PUMP-101'},headers={'X-API-Key':'invalid','Idempotency-Key':'key-long-enough'}).status_code==401


def test_missing_writer_configuration(client,keys,monkeypatch):
    monkeypatch.delenv('INDUSTRIAL_OPS_WRITE_KEY')
    assert client.get('/api/tickets',headers=keys['writer']).status_code==503


def test_anonymous_list_denied(client):
    assert client.get('/api/tickets').status_code==401


def test_creates_ticket_with_citations(submit):
    r=submit(NORMAL)
    assert r.status_code==201
    assert r.json()['ticket']['citations']
    assert r.json()['ticket']['status']=='approved_for_mock_dispatch'


def test_reject_bad_asset(client,keys):
    r=client.post('/api/tickets',json={'summary':NORMAL,'asset':'../secret'},headers={**keys['writer'],'Idempotency-Key':'key-long-enough'})
    assert r.status_code==422


def test_reject_short_summary(client,keys):
    r=client.post('/api/tickets',json={'summary':'short','asset':'TAG-1'},headers={**keys['writer'],'Idempotency-Key':'key-long-enough'})
    assert r.status_code==422


def test_reject_oversized_summary(client,keys):
    r=client.post('/api/tickets',json={'summary':'A'*700,'asset':'TAG-1'},headers={**keys['writer'],'Idempotency-Key':'key-long-enough'})
    assert r.status_code==422


def test_reject_control_char(client,keys):
    r=client.post('/api/tickets',json={'summary':'Machine reported\nunauthorized alarm','asset':'TAG-1'},headers={**keys['writer'],'Idempotency-Key':'key-long-enough'})
    assert r.status_code==422


def test_require_idempotency_key(client,keys):
    assert client.post('/api/tickets',json={'summary':NORMAL,'asset':'TAG-1'},headers=keys['writer']).status_code==400


def test_replay_is_idempotent(submit):
    a=submit(NORMAL,key='repeat-key-test-1234')
    b=submit(NORMAL,key='repeat-key-test-1234')
    assert a.json()['ticket']['id']==b.json()['ticket']['id']
    assert b.json()['created'] is False


def test_idempotency_conflict(submit):
    a=submit(NORMAL,key='conflict-key-test-1234')
    b=submit(DANGER,key='conflict-key-test-1234')
    assert a.status_code==201 and b.status_code==409


def test_review_denied_to_writer(client,keys,submit):
    tid=submit(DANGER).json()['ticket']['id']
    assert client.post(f'/api/tickets/{tid}/review',headers=keys['writer'],json={'decision':'approve','reason':'Reviewed sample safety issue'}).status_code==401


def test_high_risk_requires_review(submit):
    t=submit(DANGER).json()['ticket']
    assert t['risk']=='high'
    assert t['status']=='pending_review'


def test_reviewer_can_approve(client,keys,submit):
    tid=submit(DANGER).json()['ticket']['id']
    r=client.post(f'/api/tickets/{tid}/review',headers=keys['reviewer'],json={'decision':'approve','reason':'Local synthetic example approved for mock dispatch'})
    assert r.status_code==200
    assert r.json()['status']=='approved_for_mock_dispatch'
    assert client.get('/api/outbox',headers=keys['reviewer']).json()[0]['ticket_id']==tid


def test_reviewer_can_reject(client,keys,submit):
    tid=submit(DANGER).json()['ticket']['id']
    r=client.post(f'/api/tickets/{tid}/review',headers=keys['reviewer'],json={'decision':'reject','reason':'Simulation review rejects this ticket'})
    assert r.json()['status']=='rejected'
    assert client.get('/api/outbox',headers=keys['reviewer']).json()==[]


def test_duplicate_decision_fails(client,keys,submit):
    tid=submit(DANGER).json()['ticket']['id']
    body={'decision':'reject','reason':'Already reviewed as a rejected mock ticket'}
    assert client.post(f'/api/tickets/{tid}/review',headers=keys['reviewer'],json=body).status_code==200
    assert client.post(f'/api/tickets/{tid}/review',headers=keys['reviewer'],json=body).status_code==409


def test_missing_ticket_returns_404(client,keys):
    assert client.get('/api/tickets/not-found',headers=keys['writer']).status_code==404


def test_reviewer_role_required_for_audit(client,keys):
    assert client.get('/api/audit',headers=keys['writer']).status_code==401


def test_audit_has_creation(client,keys,submit):
    tid=submit(NORMAL).json()['ticket']['id']
    events=client.get('/api/audit?ticket_id='+tid,headers=keys['reviewer']).json()
    assert [r['event'] for r in events][:2] == ['ticket.created','outbox.enqueued']


def test_mock_dispatch(client,keys,submit):
    tid=submit(NORMAL).json()['ticket']['id']
    r=client.post('/api/mock-worker/process',headers=keys['reviewer'])
    assert r.json()['state']=='delivered_mock'
    t=client.get('/api/tickets/'+tid,headers=keys['writer']).json()
    assert t['status']=='mock_dispatched'


def test_mock_failure_retry(client,keys,submit):
    submit(NORMAL)
    a=client.post('/api/mock-worker/process?simulate_failure=true',headers=keys['reviewer']).json()
    b=client.post('/api/mock-worker/process',headers=keys['reviewer']).json()
    assert a['state']=='retry' and b['state']=='delivered_mock'
    assert b['attempts']==2


def test_mock_deadletter_after_three_failures(client,keys,submit):
    submit(NORMAL)
    states=[client.post('/api/mock-worker/process?simulate_failure=true',headers=keys['reviewer']).json()['state'] for _ in range(3)]
    assert states==['retry','retry','dead_letter']
    assert client.post('/api/mock-worker/process',headers=keys['reviewer']).json() is None


def test_unknown_request_stays_pending(submit):
    assert submit(UNKNOWN).json()['ticket']['status']=='pending_review'


def test_concurrent_replay_one_record(client,keys):
    def send(_):
        return client.post('/api/tickets',json={'summary':NORMAL,'asset':'PUMP-101'},headers={**keys['writer'],'Idempotency-Key':'concurrency-replay-key-1234567890'})
    with ThreadPoolExecutor(max_workers=8) as pool:
        results=list(pool.map(send,range(12)))
    assert all(r.status_code==201 for r in results)
    assert len({r.json()['ticket']['id'] for r in results})==1
    assert len(client.get('/api/tickets',headers=keys['writer']).json())==1


def test_wrong_role_cannot_process_outbox(client,keys):
    assert client.post('/api/mock-worker/process',headers=keys['writer']).status_code==401


def test_no_public_ticket_access(client):
    assert client.get('/api/tickets').status_code==401
