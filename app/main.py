import os
import secrets
import string
from contextlib import asynccontextmanager
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import RedirectResponse
from pydantic import BaseModel, HttpUrl
from redis.asyncio import Redis
from redis.exceptions import RedisError

@asynccontextmanager
async def lifespan(app):
    app.state.redis = Redis.from_url(os.getenv('REDIS_URL', 'redis://localhost:6379/0'), decode_responses=True, socket_connect_timeout=2, socket_timeout=2)
    yield
    await app.state.redis.aclose()

app = FastAPI(title='CloudLab URL Shortener', lifespan=lifespan)

class Link(BaseModel):
    url: HttpUrl

@app.get('/healthz')
async def health():
    return {'status': 'alive'}

@app.get('/readyz')
async def ready(request: Request):
    try:
        await request.app.state.redis.ping()
    except RedisError:
        raise HTTPException(503, 'Redis unavailable')
    return {'status': 'ready'}

@app.post('/api/links', status_code=201)
async def create(link: Link, request: Request):
    r = request.app.state.redis
    try:
        for _ in range(10):
            code = ''.join(secrets.choice(string.ascii_letters + string.digits) for _ in range(7))
            if await r.set(f'url:{code}', str(link.url), nx=True):
                return {'code': code, 'short_url': str(request.url_for('redirect', code=code)), 'url': str(link.url)}
    except RedisError:
        raise HTTPException(503, 'Redis unavailable')
    raise HTTPException(503, 'Could not allocate code')

@app.get('/api/links/{code}/stats')
async def stats(code: str, request: Request):
    try:
        url, clicks = await request.app.state.redis.mget(f'url:{code}', f'clicks:{code}')
    except RedisError:
        raise HTTPException(503, 'Redis unavailable')
    if url is None:
        raise HTTPException(404, 'Link not found')
    return {'code': code, 'url': url, 'clicks': int(clicks or 0)}

@app.get('/r/{code}')
async def redirect(code: str, request: Request):
    r = request.app.state.redis
    try:
        url = await r.get(f'url:{code}')
        if url is None:
            raise HTTPException(404, 'Link not found')
        await r.incr(f'clicks:{code}')
    except RedisError:
        raise HTTPException(503, 'Redis unavailable')
    return RedirectResponse(url, status_code=302, headers={'Cache-Control': 'no-store'})
