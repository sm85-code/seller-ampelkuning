"""OAuth issuer, public PKCE client registration, and explicit owner consent."""
import base64
import html
import json
import logging
import re
import secrets
from datetime import timedelta, timezone
from hashlib import sha256
from hmac import compare_digest
from urllib.parse import parse_qsl, urlencode
from fastapi import APIRouter, Depends, Request, HTTPException
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse
from starlette.concurrency import run_in_threadpool
from sqlalchemy import select, update, delete, func
from sqlalchemy.orm import Session as DB
from seller.auth import db_dep, password_matches, token_digest, audit
from seller.models import MCPOAuthClient as Client, MCPOAuthToken as Token, MCPOAuthFlow as Flow, User, now, uid
from seller.policy import may_manage_mcp

router = APIRouter()
logger = logging.getLogger("uvicorn.error")
ISSUER = "https://easyboss-mcp.ampelkuning.com"
RESOURCE = ISSUER + "/mcp"
SCOPE = "easyboss:read_write"
LEGACY_SCOPE = "easyboss:read"
INTEGRATION_SCOPE = "easyboss:integration"
VALID_SCOPES = (SCOPE, LEGACY_SCOPE, INTEGRATION_SCOPE)
MAX_CLIENTS = 1000
MAX_FLOWS = 256
MAX_ATTEMPTS = 10
COOKIE = "__Host-eb_mcp_consent"
CALLBACK = re.compile(r"https://chatgpt\.com/(?:connector_platform_oauth_redirect|connector/oauth/[A-Za-z0-9_-]+)")
PKCE = re.compile(r"[A-Za-z0-9_-]{43}")
VERIFIER = re.compile(r"[A-Za-z0-9._~-]{43,128}")
CHALLENGE = 'Bearer resource_metadata="' + ISSUER + '/.well-known/oauth-protected-resource/mcp", scope="' + SCOPE + '"'

def error(code, status=400):
    logger.warning("EasyBoss OAuth rejected: %s", code)
    return JSONResponse({"error": code}, status, headers={"Cache-Control":"no-store"})

def expired(row):
    return row.expires_at.replace(tzinfo=timezone.utc) <= now()

def opaque():
    return secrets.token_urlsafe(32)

async def bounded_body(request,limit=16384):
    body=bytearray()
    async for chunk in request.stream():
        body.extend(chunk)
        if len(body)>limit:
            raise HTTPException(413,"Permintaan terlalu besar")
    return bytes(body)

async def form(request):
    if request.headers.get("content-type","").split(";")[0] != "application/x-www-form-urlencoded":
        raise HTTPException(415, "Formulir tidak valid")
    try:
        pairs = parse_qsl((await bounded_body(request)).decode(), keep_blank_values=True, strict_parsing=True, max_num_fields=16)
        result = dict(pairs)
        if len(pairs) != len(result):
            raise ValueError()
        return result
    except (UnicodeError, ValueError):
        raise HTTPException(400, "Formulir tidak valid") from None

@router.get("/.well-known/oauth-protected-resource")
@router.get("/.well-known/oauth-protected-resource/mcp")
def resource_metadata():
    return {"resource":RESOURCE,"authorization_servers":[ISSUER],"scopes_supported":[SCOPE, INTEGRATION_SCOPE],"bearer_methods_supported":["header"]}

@router.get("/.well-known/oauth-authorization-server")
def server_metadata():
    return {"issuer":ISSUER,"authorization_endpoint":ISSUER+"/oauth/authorize",
            "token_endpoint":ISSUER+"/oauth/token","registration_endpoint":ISSUER+"/oauth/register",
            "revocation_endpoint":ISSUER+"/oauth/revoke","response_types_supported":["code"],
            "grant_types_supported":["authorization_code","refresh_token"],"code_challenge_methods_supported":["S256"],
            "token_endpoint_auth_methods_supported":["none"],"revocation_endpoint_auth_methods_supported":["none"],
            "scopes_supported":[SCOPE, INTEGRATION_SCOPE]}

@router.post("/oauth/register")
async def register(request: Request, db: DB = Depends(db_dep)):
    try:
        data = json.loads(await bounded_body(request))
        redirects = data["redirect_uris"]
        if (not isinstance(redirects,list) or len(redirects)!=1 or not isinstance(redirects[0],str)
            or not CALLBACK.fullmatch(redirects[0]) or data.get("token_endpoint_auth_method","none")!="none"
            or data.get("response_types",["code"])!=["code"]
            or set(data.get("grant_types",["authorization_code","refresh_token"]))!={"authorization_code","refresh_token"}
            or data.get("scope",SCOPE) not in VALID_SCOPES):
            return error("invalid_client_metadata")
    except (ValueError, TypeError, KeyError, AttributeError):
        return error("invalid_client_metadata")
    return await run_in_threadpool(save_client,db,redirects,data.get("scope",SCOPE))

def save_client(db,redirects,scope):
    if db.scalar(select(func.count()).select_from(Client))>=MAX_CLIENTS:
        return error("temporarily_unavailable",503)
    client = Client(redirect_uri=redirects[0],active=True)
    db.add(client)
    db.commit()
    return JSONResponse({"client_id":client.id,"redirect_uris":redirects,"token_endpoint_auth_method":"none",
        "grant_types":["authorization_code","refresh_token"],"response_types":["code"],"scope":scope},201)

@router.get("/oauth/authorize")
def authorize(request: Request, db: DB = Depends(db_dep)):
    p = dict(request.query_params)
    c = db.get(Client,p.get("client_id",""))
    # Record only fixed reason labels, never OAuth query values or credentials.
    checks = {
        "duplicate_parameter": len(request.query_params.multi_items()) != len(p),
        "client": not c or not c.active,
        "redirect_uri": c is not None and p.get("redirect_uri") != c.redirect_uri,
        "resource": p.get("resource") != RESOURCE,
        "response_type": p.get("response_type") != "code",
        "scope": p.get("scope", SCOPE) not in VALID_SCOPES,
        "pkce": p.get("code_challenge_method") != "S256" or not PKCE.fullmatch(p.get("code_challenge", "")),
        "state": not 1 <= len(p.get("state", "")) <= 1024,
    }
    if any(checks.values()):
        logger.warning("EasyBoss OAuth authorize rejected: %s", ",".join(k for k,v in checks.items() if v))
        return error("invalid_request")
    flow, csrf = opaque(), opaque()
    db.execute(delete(Flow).where(Flow.expires_at<=now()))
    if db.scalar(select(func.count()).select_from(Flow))>=MAX_FLOWS:
        return error("temporarily_unavailable",503)
    db.add(Flow(id=token_digest(flow),client_id=c.id,csrf_hash=token_digest(csrf),
        challenge=p["code_challenge"],state=p["state"],scope=p.get("scope",SCOPE),expires_at=now()+timedelta(minutes=5)))
    db.commit()
    write_scope = p.get("scope",SCOPE)==SCOPE
    explanation = ("Akses baca akun aktif dan aksi tulis pesanan terbatas jika diaktifkan per akun, dengan konfirmasi eksplisit."
                   if write_scope else "Akses baca akun aktif; tidak ada akses tulis.")
    consent_label = "Izinkan akses baca dan tulis terbatas" if write_scope else "Izinkan akses baca"
    if p.get("scope") == INTEGRATION_SCOPE:
        explanation = "Akses integrasi marketplace pada akun yang dikonfigurasi untuk ERP; tindakan tetap memakai izin akun dan konfirmasi yang sama."
        consent_label = "Izinkan akses integrasi marketplace"
    response=HTMLResponse('<!doctype html><html lang="id"><meta charset="utf-8"><title>Persetujuan EasyBoss</title>'
        f'<h1>Hubungkan ChatGPT ke EasyBoss</h1><p>Hanya Super Admin. {explanation}</p>'
        '<form method="post" action="/oauth/authorize">'
        f'<input type="hidden" name="flow" value="{html.escape(flow)}"><input type="hidden" name="csrf" value="{html.escape(csrf)}">'
        '<label>Email <input name="email" type="email" required maxlength="320"></label>'
        '<label>Kata sandi <input name="password" type="password" required maxlength="1024" autocomplete="current-password"></label>'
        f'<button type="submit">{consent_label}</button></form></html>')
    response.set_cookie(COOKIE,csrf,secure=True,httponly=True,samesite="lax",max_age=300,path="/")
    return response

@router.post("/oauth/authorize")
async def consent(request: Request, db: DB = Depends(db_dep)):
    if request.headers.get("origin")!=ISSUER:
        return error("access_denied",403)
    p=await form(request)
    return await run_in_threadpool(approve,db,p,request.cookies.get(COOKIE,""))

def approve(db,p,cookie):
    flow=db.get(Flow,token_digest(p.get("flow","")),with_for_update=True)
    csrf=p.get("csrf","")
    if (not flow or flow.attempted_at is not None or expired(flow) or not csrf or not compare_digest(csrf,cookie)
        or not compare_digest(token_digest(csrf),flow.csrf_hash)):
        return error("access_denied",403)
    stamp=now()
    if db.scalar(select(func.count()).select_from(Flow).where(Flow.attempted_at>=stamp-timedelta(minutes=1)))>=MAX_ATTEMPTS:
        return JSONResponse({"error":"temporarily_unavailable"},429,headers={"Retry-After":"60"})
    # Consume a consent attempt even when the submitted credentials are wrong.
    if db.execute(update(Flow).where(Flow.id==flow.id,Flow.attempted_at==None).values(attempted_at=stamp)).rowcount!=1:
        return error("access_denied",403)
    db.commit()
    u=db.scalar(select(User).where(User.email==p.get("email","").strip().casefold()))
    c=db.get(Client,flow.client_id,with_for_update=True)
    pw=p.get("password","")
    if not u or not may_manage_mcp(u) or not c or not c.active or c.owner_id not in (None,u.id):
        return error("access_denied",403)
    if not 1<=len(pw)<=1024 or not password_matches(pw,u.password_hash):
        return error("access_denied",403)
    # Atomically bind unowned registrations to their approving principal.
    if db.execute(update(Client).where(Client.id==c.id,Client.active==True,
        (Client.owner_id==None)|(Client.owner_id==u.id)).values(owner_id=u.id)).rowcount!=1:
        return error("access_denied",403)
    code=opaque()
    db.add(Token(client_id=c.id,owner_id=u.id,token_hash=token_digest(code),audience=RESOURCE,
        scope=flow.scope,expires_at=now()+timedelta(seconds=60),kind="code",family=uid(),challenge=flow.challenge))
    audit(db,u.id,"mcp_consent",channel="mcp")
    location=c.redirect_uri+"?"+urlencode({"code":code,"state":flow.state,"iss":ISSUER})
    db.commit()
    response=RedirectResponse(location,303)
    response.delete_cookie(COOKIE,secure=True,httponly=True,samesite="lax",path="/")
    return response

def token_row(db, value, lock=True):
    # Only rotation and revocation lock the row. A plain bearer check must never hold a lock for the
    # whole request: concurrent calls with one access token would otherwise queue on each other.
    query=select(Token).where(Token.token_hash==token_digest(value))
    return db.scalar(query.with_for_update() if lock else query)

def revoke_family(db,row):
    db.execute(update(Token).where(Token.family==row.family,Token.client_id==row.client_id).values(revoked=True))

def issue(db,row):
    access,refresh=opaque(),opaque()
    for value,kind,seconds in ((access,"access",900),(refresh,"refresh",2592000)):
        db.add(Token(client_id=row.client_id,owner_id=row.owner_id,token_hash=token_digest(value),
            audience=RESOURCE,scope=row.scope,expires_at=now()+timedelta(seconds=seconds),kind=kind,family=row.family))
    return {"access_token":access,"refresh_token":refresh,"token_type":"Bearer","expires_in":900,"scope":row.scope}

@router.post("/oauth/token")
async def exchange(request: Request, db: DB = Depends(db_dep)):
    p=await form(request)
    grant=p.get("grant_type")
    if grant not in ("authorization_code","refresh_token"):
        return error("unsupported_grant_type")
    # A refresh grant may omit the resource indicator; rotate() still requires
    # the stored token's exact audience, client, owner and original scope.
    resource = p.get("resource", RESOURCE if grant == "refresh_token" else "")
    if resource != RESOURCE or p.get("scope", SCOPE) not in VALID_SCOPES:
        return error("invalid_target")
    kind="code" if grant=="authorization_code" else "refresh"
    return await run_in_threadpool(rotate,db,p,kind)

def rotate(db,p,kind):
    row=token_row(db,p.get("code" if kind=="code" else "refresh_token",""))
    if not row or row.client_id!=p.get("client_id") or row.kind!=kind or expired(row) or row.audience!=RESOURCE or row.scope not in VALID_SCOPES or not row.family:
        return error("invalid_grant")
    if p.get("scope",row.scope)!=row.scope:
        return error("invalid_grant")
    c=db.get(Client,row.client_id)
    u=db.get(User,row.owner_id)
    if not c or not c.active or c.owner_id!=row.owner_id or not u or not may_manage_mcp(u):
        return error("invalid_grant")
    if kind=="code":
        v=p.get("code_verifier","")
        if (p.get("redirect_uri")!=c.redirect_uri or not VERIFIER.fullmatch(v)
            or not compare_digest(base64.urlsafe_b64encode(sha256(v.encode()).digest()).decode().rstrip("="),row.challenge or "")):
            return error("invalid_grant")
    if row.revoked:
        if kind=="refresh":
            revoke_family(db,row)
            db.commit()
        return error("invalid_grant")
    if db.execute(update(Token).where(Token.id==row.id,Token.revoked==False).values(revoked=True)).rowcount!=1:
        if kind=="refresh":
            revoke_family(db,row)
            db.commit()
        return error("invalid_grant")
    if kind=="refresh":
        revoke_family(db,row)
    payload=issue(db,row)
    db.commit()
    return JSONResponse(payload,headers={"Cache-Control":"no-store","Pragma":"no-cache"})

@router.post("/oauth/revoke")
async def revoke(request: Request, db: DB = Depends(db_dep)):
    p=await form(request)
    return await run_in_threadpool(drop,db,p)

def drop(db,p):
    row=token_row(db,p.get("token",""))
    if row and row.client_id==p.get("client_id") and row.family:
        revoke_family(db,row)
        db.commit()
    return JSONResponse({})

def principal(request: Request, db: DB):
    header=request.headers.get("authorization","")
    def unauthorized():
        raise HTTPException(401,"Token OAuth tidak valid",headers={"WWW-Authenticate":CHALLENGE})
    if len(request.headers.getlist("authorization"))!=1 or not header.startswith("Bearer ") or len(header)>256:
        unauthorized()
    row=token_row(db,header[7:],lock=False)
    if not row or row.kind!="access" or row.revoked or expired(row) or row.audience!=RESOURCE or row.scope not in VALID_SCOPES or not row.family:
        unauthorized()
    c=db.get(Client,row.client_id)
    u=db.get(User,row.owner_id)
    if not c or not c.active or c.owner_id!=row.owner_id or not u or not u.active:
        unauthorized()
    if not may_manage_mcp(u):
        raise HTTPException(403,"Hanya Super Admin")
    request.state.mcp_scope = row.scope
    return u
