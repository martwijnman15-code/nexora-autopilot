import pytest
from fastapi.testclient import TestClient
from app.main import create_app

@pytest.fixture
def client(tmp_path):
    with TestClient(create_app(f"sqlite:///{tmp_path / 'test.db'}")) as client:
        yield client

def signup(client, email):
    response = client.post('/api/v1/auth/register', json={'email': email, 'password': 'correct horse battery staple'})
    assert response.status_code == 201
    return {'Authorization': 'Bearer ' + response.json()['access_token']}

def test_authentication_rejects_invalid_credentials(client):
    signup(client, 'alice@example.com')
    assert client.post('/api/v1/auth/login', json={'email':'alice@example.com','password':'incorrect'}).status_code == 401
    assert client.get('/api/v1/organizations').status_code == 401

def test_tenant_isolation_and_repository_ownership(client):
    a, b = signup(client, 'alice@example.com'), signup(client, 'bob@example.com')
    org = client.post('/api/v1/organizations', headers=a, json={'name':'A'}).json()['id']
    project = client.post(f'/api/v1/organizations/{org}/projects', headers=a, json={'name':'P'}).json()['id']
    assert client.get(f'/api/v1/organizations/{org}/projects', headers=b).status_code == 404
    assert client.post(f'/api/v1/organizations/{org}/projects', headers=b, json={'name':'bad'}).status_code == 404
    response = client.post(f'/api/v1/organizations/{org}/projects/{project}/repositories', headers=a, json={'name':'repo','url':'https://github.com/org/repo'})
    assert response.status_code == 201
    assert client.get(f'/api/v1/organizations/{org}/audit', headers=b).status_code == 404

def test_role_authorization(client):
    owner, observer = signup(client, 'owner@example.com'), signup(client, 'observer@example.com')
    org = client.post('/api/v1/organizations', headers=owner, json={'name':'Org'}).json()['id']
    added = client.post(f'/api/v1/organizations/{org}/members', headers=owner, json={'email':'observer@example.com','role':'observer'})
    assert added.status_code == 201
    assert client.get(f'/api/v1/organizations/{org}/projects', headers=observer).status_code == 200
    assert client.post(f'/api/v1/organizations/{org}/projects', headers=observer, json={'name':'No'}).status_code == 403
    assert client.get(f'/api/v1/organizations/{org}/audit', headers=observer).status_code == 403

def test_token_revocation_and_duplicate_registration(client):
    headers = signup(client, 'alice@example.com')
    assert client.post('/api/v1/auth/register', json={'email':'alice@example.com','password':'correct horse battery staple'}).status_code == 409
    assert client.post('/api/v1/auth/logout', headers=headers).status_code == 204
    assert client.get('/api/v1/organizations', headers=headers).status_code == 401

def test_duplicate_projects_return_conflict(client):
    headers = signup(client, 'owner@example.com')
    org = client.post('/api/v1/organizations', headers=headers, json={'name':'Org'}).json()['id']
    url = f'/api/v1/organizations/{org}/projects'
    assert client.post(url, headers=headers, json={'name':'Same'}).status_code == 201
    assert client.post(url, headers=headers, json={'name':'Same'}).status_code == 409

def test_project_id_cannot_cross_organization(client):
    headers = signup(client, 'owner@example.com')
    first = client.post('/api/v1/organizations', headers=headers, json={'name':'First'}).json()['id']
    second = client.post('/api/v1/organizations', headers=headers, json={'name':'Second'}).json()['id']
    project = client.post(f'/api/v1/organizations/{first}/projects', headers=headers, json={'name':'P'}).json()['id']
    result = client.post(f'/api/v1/organizations/{second}/projects/{project}/repositories', headers=headers, json={'name':'repo','url':'https://github.com/a/b'})
    assert result.status_code == 404

def test_dashboard_is_served(client):
    response = client.get('/')
    assert response.status_code == 200
    assert 'Nexora' in response.text
    assert client.get('/static/app.js').status_code == 200

def test_local_session_requires_explicit_mode_and_same_origin(tmp_path):
    path = f"sqlite:///{tmp_path / 'local.db'}"
    with TestClient(create_app(path, local_mode=True), base_url='http://localhost:8766', client=('127.0.0.1', 1234)) as local:
        assert local.post('/api/v1/local/session').status_code == 403
        assert local.post('/api/v1/local/session', headers={'Origin':'https://evil.example'}).status_code == 403
        response = local.post('/api/v1/local/session', headers={'Origin':'http://localhost:8766'})
        assert response.status_code == 200
        assert local.get('/api/v1/organizations', headers={'Authorization':'Bearer '+response.json()['access_token']}).status_code == 200
    with TestClient(create_app(path), base_url='http://localhost:8766', client=('127.0.0.1', 1234)) as standard:
        assert standard.post('/api/v1/local/session', headers={'Origin':'http://localhost:8766'}).status_code == 404

def test_agent_endpoint_requires_local_session_and_valid_agent(tmp_path, monkeypatch):
    import app.main as module
    monkeypatch.setattr(module, 'run_agent', lambda agent, task: 'Antwoord voor ' + agent + ': ' + task)
    with TestClient(create_app(f"sqlite:///{tmp_path / 'agent.db'}", local_mode=True), base_url='http://localhost:8766', client=('127.0.0.1', 1234)) as local:
        assert local.post('/api/v1/local/agent', json={'agent':'Bug Hunter', 'task':'Bekijk dit'}).status_code == 401
        token = local.post('/api/v1/local/session', headers={'Origin':'http://localhost:8766'}).json()['access_token']
        headers = {'Authorization':'Bearer '+token}
        assert local.post('/api/v1/local/agent', headers=headers, json={'agent':'Onbekend', 'task':'Bekijk dit'}).status_code == 422
        response = local.post('/api/v1/local/agent', headers=headers, json={'agent':'Bug Hunter', 'task':'Bekijk dit'})
        assert response.status_code == 200
        assert response.json()['answer'] == 'Antwoord voor Bug Hunter: Bekijk dit'


def test_custom_agents_and_models_can_be_saved(tmp_path, monkeypatch):
    import app.main as module
    monkeypatch.setattr(module, 'ollama_models', lambda: ['qwen:test'])
    monkeypatch.setattr(module, 'run_ollama', lambda model, task, instruction: f'{model}: {instruction}: {task}')
    with TestClient(create_app(f"sqlite:///{tmp_path / 'custom.db'}", local_mode=True), base_url='http://localhost:8766', client=('127.0.0.1', 1234)) as client:
        token = client.post('/api/v1/local/session', headers={'Origin':'http://localhost:8766'}).json()['access_token']
        headers = {'Authorization':'Bearer '+token}
        assert client.get('/api/v1/local/models', headers=headers).json()['models'] == ['qwen:test']
        agent = client.post('/api/v1/local/agents', headers=headers, json={'name':'Mijn helper','instructions':'Wees kort'}).json()
        assert client.get('/api/v1/local/agents', headers=headers).json()[0]['name'] == 'Mijn helper'
        result = client.post('/api/v1/local/chat', headers=headers, json={'model':'qwen:test','agent_id':agent['id'],'task':'Hallo'})
        assert result.json()['answer'] == 'qwen:test: Wees kort: Hallo'
        assert client.post('/api/v1/local/chat', headers=headers, json={'model':'missing','task':'Hallo'}).status_code == 400

def test_download_local_model_requires_valid_name(tmp_path, monkeypatch):
    import app.main as module
    monkeypatch.setattr(module, 'pull_ollama', lambda name: None)
    with TestClient(create_app(f"sqlite:///{tmp_path / 'pull.db'}", local_mode=True), base_url='http://localhost:8766', client=('127.0.0.1', 1234)) as client:
        token = client.post('/api/v1/local/session', headers={'Origin':'http://localhost:8766'}).json()['access_token']
        headers={'Authorization':'Bearer '+token}
        assert client.post('/api/v1/local/models',headers=headers,json={'name':'qwen3:0.6b'}).status_code == 200
        assert client.post('/api/v1/local/models',headers=headers,json={'name':'../../etc/passwd'}).status_code == 422
