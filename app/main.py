"""Nexora Phase 1 API. No repository content is executed by this service."""
import hashlib
import json
import re
import urllib.request
import urllib.error
import hmac
import os
import secrets
import shutil
import subprocess
import tempfile
import threading
import time
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Literal

from fastapi import Depends, FastAPI, Header, HTTPException, Request, Response
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import ForeignKey, Integer, String, UniqueConstraint, create_engine, event, select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import DeclarativeBase, Mapped, Session, mapped_column, sessionmaker

class Base(DeclarativeBase): pass
class User(Base):
    __tablename__ = 'users'
    id: Mapped[int] = mapped_column(primary_key=True)
    email: Mapped[str] = mapped_column(String(254), unique=True, index=True)
    password_hash: Mapped[str] = mapped_column(String(256))
class LoginSession(Base):
    __tablename__ = 'login_sessions'
    token_hash: Mapped[str] = mapped_column(String(64), primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey('users.id', ondelete='CASCADE'))
    expires_at: Mapped[int] = mapped_column(Integer)
class Organization(Base):
    __tablename__ = 'organizations'
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(120))
class Membership(Base):
    __tablename__ = 'memberships'
    __table_args__ = (UniqueConstraint('organization_id', 'user_id'),)
    id: Mapped[int] = mapped_column(primary_key=True)
    organization_id: Mapped[int] = mapped_column(ForeignKey('organizations.id'), index=True)
    user_id: Mapped[int] = mapped_column(ForeignKey('users.id'), index=True)
    role: Mapped[str] = mapped_column(String(20))
class Project(Base):
    __tablename__ = 'projects'
    __table_args__ = (UniqueConstraint('organization_id', 'name'),)
    id: Mapped[int] = mapped_column(primary_key=True)
    organization_id: Mapped[int] = mapped_column(ForeignKey('organizations.id'), index=True)
    name: Mapped[str] = mapped_column(String(120))
class Repository(Base):
    __tablename__ = 'repositories'
    __table_args__ = (UniqueConstraint('project_id', 'name'),)
    id: Mapped[int] = mapped_column(primary_key=True)
    project_id: Mapped[int] = mapped_column(ForeignKey('projects.id'), index=True)
    name: Mapped[str] = mapped_column(String(120))
    url: Mapped[str] = mapped_column(String(500))
class Audit(Base):
    __tablename__ = 'audit_logs'
    id: Mapped[int] = mapped_column(primary_key=True)
    organization_id: Mapped[int] = mapped_column(ForeignKey('organizations.id'), index=True)
    actor_id: Mapped[int] = mapped_column(ForeignKey('users.id'))
    action: Mapped[str] = mapped_column(String(80))
    target: Mapped[str] = mapped_column(String(200))
    created_at: Mapped[int] = mapped_column(Integer, default=lambda: int(time.time()))

class CustomAgent(Base):
    __tablename__ = 'custom_agents'
    id: Mapped[int] = mapped_column(primary_key=True)
    owner_id: Mapped[int] = mapped_column(ForeignKey('users.id'), index=True)
    name: Mapped[str] = mapped_column(String(120))
    instructions: Mapped[str] = mapped_column(String(4000))

class CustomAgentInput(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    instructions: str = Field(default='', max_length=4000)

class ChatInput(BaseModel):
    task: str = Field(min_length=1, max_length=10000)
    model: str = Field(default='chatgpt', min_length=1, max_length=120)
    agent_id: int | None = None


def ollama_models():
    try:
        with urllib.request.urlopen('http://127.0.0.1:11434/api/tags', timeout=3) as response:
            data = json.load(response)
        return [entry['name'] for entry in data.get('models', []) if isinstance(entry.get('name'), str)]
    except (OSError, ValueError, KeyError):
        raise RuntimeError('Ollama is unavailable. Start it with “ollama serve” and try again.') from None


class ModelInput(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    @field_validator('name')
    @classmethod
    def validate_model_name(cls, value):
        if not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9._-]*(?::[A-Za-z0-9][A-Za-z0-9._-]*)?', value):
            raise ValueError('Invalid model name')
        return value


def pull_ollama(name):
    body = json.dumps({'model': name, 'stream': False}).encode()
    req = urllib.request.Request('http://127.0.0.1:11434/api/pull', data=body, headers={'Content-Type':'application/json'})
    try:
        with urllib.request.urlopen(req, timeout=1800) as response:
            result = json.load(response)
        if result.get('status') != 'success':
            raise RuntimeError('The model was not downloaded. Check the model name.')
    except (OSError, ValueError):
        raise RuntimeError('Download failed. Check Ollama, the model name and your connection.') from None


def run_ollama(model, task, instruction):
    body = json.dumps({'model':model, 'prompt':task, 'system':instruction, 'stream':False}).encode()
    request = urllib.request.Request('http://127.0.0.1:11434/api/generate', data=body, headers={'Content-Type':'application/json'})
    try:
        with urllib.request.urlopen(request, timeout=180) as response:
            answer = json.load(response).get('response', '')
        if not answer:
            raise RuntimeError('The local model returned no answer.')
        return answer[:30000]
    except (OSError, ValueError):
        raise RuntimeError('The local model is unavailable or returned an error. Check Ollama and try again.') from None

AGENT_TYPES = Literal['Bug Hunter', 'Security Guardian', 'Test Engineer', 'Performance Agent', 'Documentation Agent', 'Architecture Agent']
_agent_lock = threading.BoundedSemaphore(1)

class AgentRequest(BaseModel):
    agent: AGENT_TYPES
    task: str = Field(min_length=1, max_length=10000)


def run_agent(agent: str, task: str) -> str:
    """Ask the logged-in Codex CLI for text; no repository or shell tools are enabled."""
    executable = shutil.which('codex')
    if not executable:
        raise RuntimeError('Codex CLI was not found. Install Codex and sign in.')
    command = [executable, 'exec', '--ignore-user-config', '--disable', 'shell_tool',
        '--disable', 'unified_exec', '--disable', 'plugins', '--disable', 'apps',
        '--disable', 'browser_use', '--disable', 'computer_use', '--disable', 'multi_agent',
        '--ephemeral', '--skip-git-repo-check', '--sandbox', 'read-only', '-']
    prompt = ('You are the ' + agent + ' agent. Reply in English unless the user requests another language. '
        'Give advice based only on the information below. '
        'Do not use tools or make assumptions about local files.\n\nTask:\n' + task)
    if not _agent_lock.acquire(blocking=False):
        raise RuntimeError('An agent is already running. Try again when it finishes.')
    try:
        with tempfile.TemporaryDirectory(prefix='nexora-agent-') as directory:
            result = subprocess.run(command, input=prompt, text=True, capture_output=True,
                                    cwd=directory, timeout=120, check=False)
        if result.returncode != 0:
            raise RuntimeError('Codex could not retrieve an answer. Check your Codex sign-in and network connection.')
        answer = result.stdout.strip()
        if not answer:
            raise RuntimeError('Codex returned no answer.')
        return answer[:30000]
    except subprocess.TimeoutExpired:
        raise RuntimeError('De agent duurde te lang. Probeer opnieuw.') from None
    finally:
        _agent_lock.release()

class Credentials(BaseModel):
    email: str = Field(min_length=3, max_length=254)
    password: str = Field(min_length=1, max_length=1024)
    @field_validator('email')
    @classmethod
    def email_valid(cls, value):
        value = value.strip().lower()
        if value.count('@') != 1 or any(c.isspace() for c in value) or not all(value.split('@')):
            raise ValueError('Invalid email')
        return value
class Named(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    @field_validator('name')
    @classmethod
    def trim_name(cls, value):
        value = value.strip()
        if not value: raise ValueError('Name cannot be blank')
        return value
class RepoInput(Named):
    url: str = Field(min_length=1, max_length=500)
class MemberInput(BaseModel):
    email: str = Field(min_length=3, max_length=254)
    role: Literal['administrator', 'developer', 'reviewer', 'observer']

def password_hash(password):
    salt = secrets.token_hex(16)
    digest = hashlib.scrypt(password.encode(), salt=bytes.fromhex(salt), n=16384, r=8, p=1).hex()
    return salt + ':' + digest

def verify_password(password, encoded):
    salt, digest = encoded.split(':')
    return hmac.compare_digest(hashlib.scrypt(password.encode(), salt=bytes.fromhex(salt), n=16384, r=8, p=1).hex(), digest)

def create_app(database_url=None, local_mode=None):
    if local_mode is None:
        local_mode = os.environ.get("NEXORA_LOCAL_MODE") == "1"
    url = database_url or os.environ.get('DATABASE_URL', 'sqlite:///./nexora.db')
    engine = create_engine(url, connect_args={'check_same_thread': False} if url.startswith('sqlite') else {}, pool_pre_ping=True)
    if url.startswith('sqlite'):
        @event.listens_for(engine, 'connect')
        def enable_foreign_keys(connection, _):
            connection.execute('PRAGMA foreign_keys=ON')
    factory = sessionmaker(engine, expire_on_commit=False)
    @asynccontextmanager
    async def lifespan(_app):
        Base.metadata.create_all(engine)
        yield
        engine.dispose()
    app = FastAPI(title='Nexora Autopilot', version='0.1.0', lifespan=lifespan)
    static_dir = Path(__file__).parent / 'static'
    app.mount('/static', StaticFiles(directory=static_dir), name='static')
    @app.get('/', include_in_schema=False)
    def dashboard():
        return FileResponse(static_dir / 'index.html')
    def db_session():
        with factory() as db:
            yield db
    def user_session(authorization: str | None = Header(default=None), db: Session = Depends(db_session)):
        if not authorization or not authorization.startswith('Bearer '): raise HTTPException(401, 'Authentication required')
        token_hash = hashlib.sha256(authorization[7:].encode()).hexdigest()
        session = db.get(LoginSession, token_hash)
        if not session or session.expires_at <= int(time.time()): raise HTTPException(401, 'Invalid or expired session')
        user = db.get(User, session.user_id)
        if not user: raise HTTPException(401, 'Invalid session')
        return user, session
    def membership(db, user, org_id, roles=None):
        m = db.scalar(select(Membership).where(Membership.organization_id == org_id, Membership.user_id == user.id))
        if not m: raise HTTPException(404, 'Organization not found')
        if roles and m.role not in roles: raise HTTPException(403, 'Insufficient permissions')
        return m
    def audit(db, org, user, action, target):
        db.add(Audit(organization_id=org, actor_id=user.id, action=action, target=str(target)))
    def commit(db):
        try: db.commit()
        except IntegrityError:
            db.rollback()
            raise HTTPException(409, 'Resource already exists or is invalid')
    def flush(db):
        try: db.flush()
        except IntegrityError:
            db.rollback()
            raise HTTPException(409, 'Resource already exists or is invalid')
    def issue(db, user):
        token = secrets.token_urlsafe(32)
        db.add(LoginSession(token_hash=hashlib.sha256(token.encode()).hexdigest(), user_id=user.id, expires_at=int(time.time()) + 8*3600))
        commit(db)
        return {'access_token': token, 'token_type': 'bearer', 'expires_in': 8*3600}
    @app.get('/health/live')
    def live(): return {'status':'ok'}
    @app.get('/health/ready')
    def ready(db: Session = Depends(db_session)):
        try: db.execute(text('SELECT 1'))
        except Exception: raise HTTPException(503, 'Database unavailable')
        return {'status':'ok'}
    if local_mode:
        @app.post('/api/v1/local/session')
        def local_session(request: Request, db: Session = Depends(db_session)):
            # Local mode is opt-in; reject cross-origin and non-loopback callers.
            host = request.headers.get('host', '')
            origin = request.headers.get('origin', '')
            if (not request.client or request.client.host not in ('127.0.0.1', '::1')
                    or host.split(':')[0] not in ('localhost', '127.0.0.1')
                    or origin != 'http://' + host):
                raise HTTPException(403, 'Local same-origin requests only')
            user = db.scalar(select(User).where(User.email == 'local@nexora.invalid'))
            if not user:
                user = User(email='local@nexora.invalid', password_hash=password_hash(secrets.token_urlsafe(40)))
                db.add(user); flush(db)
                org = Organization(name='My workspace'); db.add(org); flush(db)
                db.add(Membership(organization_id=org.id, user_id=user.id, role='owner'))
                audit(db, org.id, user, 'organization.create', org.id)
                commit(db)
            return issue(db, user)
        def local_user(auth=Depends(user_session)):
            if auth[0].email != 'local@nexora.invalid':
                raise HTTPException(403, 'Only the local workspace can run agents')
            return auth[0]

        @app.get('/api/v1/local/models')
        def local_models(user=Depends(local_user)):
            try: return {'models': ollama_models()}
            except RuntimeError as exc: raise HTTPException(503, str(exc)) from None

        @app.post('/api/v1/local/models')
        def download_model(data: ModelInput, user=Depends(local_user)):
            try:
                pull_ollama(data.name)
                return {'status':'ready', 'name':data.name}
            except RuntimeError as exc: raise HTTPException(503, str(exc)) from None

        @app.get('/api/v1/local/agents')
        def list_agents(user=Depends(local_user), db: Session = Depends(db_session)):
            return [{'id':a.id,'name':a.name,'instructions':a.instructions} for a in db.scalars(select(CustomAgent).where(CustomAgent.owner_id == user.id).order_by(CustomAgent.id))]

        @app.post('/api/v1/local/agents', status_code=201)
        def add_agent(data: CustomAgentInput, user=Depends(local_user), db: Session = Depends(db_session)):
            if not data.name.strip(): raise HTTPException(422, 'Name is required')
            agent = CustomAgent(owner_id=user.id, name=data.name.strip(), instructions=data.instructions.strip())
            db.add(agent); commit(db)
            return {'id':agent.id, 'name':agent.name, 'instructions':agent.instructions}

        @app.post('/api/v1/local/chat')
        def chat(data: ChatInput, user=Depends(local_user), db: Session = Depends(db_session)):
            if not data.task.strip(): raise HTTPException(422, 'Task is required')
            instruction = ''
            if data.agent_id is not None:
                agent = db.scalar(select(CustomAgent).where(CustomAgent.id == data.agent_id, CustomAgent.owner_id == user.id))
                if not agent: raise HTTPException(404, 'Agent not found')
                instruction = agent.instructions
            try:
                if data.model == 'chatgpt':
                    return {'answer':run_agent('assistant', ('Instructions: ' + instruction + '\n\n' if instruction else '') + data.task)}
                if data.model not in ollama_models(): raise HTTPException(400, 'Model is not installed in Ollama')
                return {'answer':run_ollama(data.model, data.task, instruction)}
            except RuntimeError as exc: raise HTTPException(503, str(exc)) from None

        @app.post('/api/v1/local/agent')
        def local_agent(data: AgentRequest, auth=Depends(user_session)):
            if auth[0].email != 'local@nexora.invalid':
                raise HTTPException(403, 'Only the local workspace can run agents')
            try:
                return {'answer': run_agent(data.agent, data.task.strip())}
            except RuntimeError as exc:
                raise HTTPException(503, str(exc)) from None
    @app.post('/api/v1/auth/register', status_code=201)
    def register(data: Credentials, db: Session = Depends(db_session)):
        if data.email == 'local@nexora.invalid': raise HTTPException(403, 'Reserved account')
        if len(data.password) < 12: raise HTTPException(422, 'Password must be at least 12 characters')
        user = User(email=data.email, password_hash=password_hash(data.password))
        db.add(user); commit(db)
        return issue(db, user)
    @app.post('/api/v1/auth/login')
    def login(data: Credentials, db: Session = Depends(db_session)):
        user = db.scalar(select(User).where(User.email == data.email))
        if not user or not verify_password(data.password, user.password_hash): raise HTTPException(401, 'Invalid credentials')
        return issue(db, user)
    @app.post('/api/v1/auth/logout', status_code=204)
    def logout(auth=Depends(user_session), db: Session = Depends(db_session)):
        db.delete(auth[1]); commit(db)
        return Response(status_code=204)
    @app.post('/api/v1/organizations', status_code=201)
    def create_org(data: Named, auth=Depends(user_session), db: Session = Depends(db_session)):
        org = Organization(name=data.name); db.add(org); flush(db)
        db.add(Membership(organization_id=org.id, user_id=auth[0].id, role='owner'))
        audit(db, org.id, auth[0], 'organization.create', org.id); commit(db)
        return {'id':org.id, 'name':org.name}
    @app.get('/api/v1/organizations')
    def list_orgs(auth=Depends(user_session), db: Session = Depends(db_session)):
        rows = db.execute(select(Organization, Membership.role).join(Membership, Membership.organization_id == Organization.id).where(Membership.user_id == auth[0].id).order_by(Organization.id).limit(100)).all()
        return [{'id':o.id,'name':o.name,'role':role} for o, role in rows]
    @app.post('/api/v1/organizations/{org_id}/members', status_code=201)
    def add_member(org_id:int, data:MemberInput, auth=Depends(user_session), db: Session = Depends(db_session)):
        membership(db, auth[0], org_id, {'owner','administrator'})
        user = db.scalar(select(User).where(User.email == data.email.strip().lower()))
        if not user: raise HTTPException(404, 'User not found')
        db.add(Membership(organization_id=org_id, user_id=user.id, role=data.role))
        audit(db, org_id, auth[0], 'member.add', user.id); commit(db)
        return {'user_id':user.id,'role':data.role}
    @app.post('/api/v1/organizations/{org_id}/projects', status_code=201)
    def create_project(org_id:int, data:Named, auth=Depends(user_session), db: Session = Depends(db_session)):
        membership(db, auth[0], org_id, {'owner','administrator','developer'})
        project = Project(organization_id=org_id, name=data.name); db.add(project); flush(db)
        audit(db, org_id, auth[0], 'project.create', project.id); commit(db)
        return {'id':project.id,'name':project.name}
    @app.get('/api/v1/organizations/{org_id}/projects')
    def projects(org_id:int, auth=Depends(user_session), db: Session = Depends(db_session)):
        membership(db, auth[0], org_id)
        return [{'id':p.id,'name':p.name} for p in db.scalars(select(Project).where(Project.organization_id == org_id).order_by(Project.id).limit(100))]
    @app.post('/api/v1/organizations/{org_id}/projects/{project_id}/repositories', status_code=201)
    def create_repo(org_id:int, project_id:int, data:RepoInput, auth=Depends(user_session), db: Session = Depends(db_session)):
        membership(db, auth[0], org_id, {'owner','administrator','developer'})
        project = db.scalar(select(Project).where(Project.id == project_id, Project.organization_id == org_id))
        if not project: raise HTTPException(404, 'Project not found')
        repo = Repository(project_id=project.id, name=data.name, url=data.url); db.add(repo); flush(db)
        audit(db, org_id, auth[0], 'repository.create', repo.id); commit(db)
        return {'id':repo.id,'name':repo.name,'url':repo.url}
    @app.get('/api/v1/organizations/{org_id}/audit')
    def logs(org_id:int, auth=Depends(user_session), db: Session = Depends(db_session)):
        membership(db, auth[0], org_id, {'owner','administrator'})
        return [{'id':a.id,'actor_id':a.actor_id,'action':a.action,'target':a.target,'created_at':a.created_at} for a in db.scalars(select(Audit).where(Audit.organization_id == org_id).order_by(Audit.id.desc()).limit(100))]
    return app

app = create_app()
