import os
import pytest
from fastapi.testclient import TestClient
from industrial_ops.api import create_app

@pytest.fixture
def keys(monkeypatch):
    monkeypatch.setenv('INDUSTRIAL_OPS_WRITE_KEY', 'W' * 32)
    monkeypatch.setenv('INDUSTRIAL_OPS_REVIEWER_KEY', 'R' * 32)
    return {'writer': {'X-API-Key': 'W' * 32}, 'reviewer': {'X-Reviewer-Key': 'R' * 32}}

@pytest.fixture
def client(tmp_path, keys):
    with TestClient(create_app(tmp_path / 'test.sqlite3')) as c:
        yield c

@pytest.fixture
def submit(client, keys):
    counter = iter(range(10000))
    def go(summary, asset='PUMP-101', key=None):
        idem = key or ('test-idempotency-key-' + str(next(counter)))
        return client.post('/api/tickets', json={'summary':summary, 'asset':asset}, headers={**keys['writer'],'Idempotency-Key':idem})
    return go
