"""Fail-closed internal session/identity foundation. No public business tools."""
from dataclasses import dataclass, field
from threading import Lock
from contextlib import contextmanager
from typing import Protocol
import re
import json
import signal
import httpx
from seller.crypto import SecretBox

ORIGIN = "https://www.easyboss.com"
IDENTITY = "/api/auth/account/getAccountInfo"
MAX_BYTES = 2 * 1024 * 1024
LOCK_TIMEOUT = 30.0
# Explicit connect/read/write/pool limits. The standalone sync worker also
# enforces a wall-clock budget (including DNS/TLS and response streaming).
HTTP_TIMEOUT = httpx.Timeout(20.0, connect=5.0, pool=5.0)


@contextmanager
def network_budget(broker):
    if not getattr(broker, "sync_worker", False):
        yield
        return
    previous = signal.getsignal(signal.SIGALRM)
    def timeout(*_):
        raise BrokerError("EasyBoss request deadline exceeded")
    signal.signal(signal.SIGALRM, timeout)
    signal.setitimer(signal.ITIMER_REAL, 30.0)
    try:
        yield
    finally:
        signal.setitimer(signal.ITIMER_REAL, 0)
        signal.signal(signal.SIGALRM, previous)


class BrokerError(RuntimeError):
    pass

class RateLimited(BrokerError):
    def __init__(self,retry_after=180):
        self.retry_after=retry_after
        super().__init__("EasyBoss membatasi permintaan")

def check_rate_limit(*,status=None,retry_after=None,data=None):
    if status==429:
        try:
            seconds=max(0,int(retry_after))
        except (TypeError,ValueError):
            seconds=180
        raise RateLimited(seconds)
    if data is not None:
        message=" ".join(str(data.get(k) or "") for k in ("result","msg","message","errorCode","error","reason","errors")).casefold()
        if (str(data.get("code"))=="429" or str(data.get("errorCode"))=="429"
                or any(word in message for word in ("toomanyrequest","too many request","rate limit","terlalu banyak permintaan","请求太频繁","请求过于频繁"))):
            raise RateLimited()

class Denied(BrokerError):
    pass

class SessionExpired(BrokerError):
    pass

def session_expired_response(data):
    """Explicit EasyBoss session rejection; never treat generic failures as expiry."""
    return (data.get("result") in ("not-login", "notLogin")
            or str(data.get("code")) == "50001"
            or "账号登录失效" in str(data.get("reason") or ""))

class IdentityMismatch(BrokerError):
    pass

class FormUnavailable(BrokerError):
    pass

class ReadGuard:
    @staticmethod
    def check(method, path, query=None, body=None):
        # Immutable exact binding. No broad GET allowance or caller-supplied URL.
        if method != "GET" or path != IDENTITY or query is not None or body is not None:
            raise Denied("read binding denied")

    @staticmethod
    def check_mcp(endpoint_id, method, path, arguments, shop_ids=()):
        from seller.mcp_catalog import check_binding
        return check_binding(endpoint_id, method, path, arguments, shop_ids)

@dataclass(frozen=True)
class AccountContext:
    account_id: str
    login_email: str = field(repr=False)
    upstream_id: str | None = field(default=None, repr=False)

@dataclass(frozen=True)
class VerifiedIdentity:
    account_id: str
    upstream_id: str = field(repr=False)
    source: str

class FormAdapter(Protocol):
    def authenticate(self, email: str, password: str) -> list[dict]:
        """Reviewed adapter only; fixed-origin authentication, no business mutation."""

class DisabledForm:
    def authenticate(self, email, password):
        raise FormUnavailable("reviewed login form contract unavailable")

class SessionBroker:
    def __init__(self, box: SecretBox, *, form_adapter=None, transport=None):
        self._box = box
        self._form = form_adapter or DisabledForm()
        self._transport = transport  # injection for deterministic tests, not user input
        self._locks = {}
        self._index_lock = Lock()

    @contextmanager
    def _locked(self, account_id, *, timeout=None):
        if not account_id:
            raise Denied("account required")
        with self._index_lock:
            lock = self._locks.setdefault(account_id, Lock())
        if not lock.acquire(timeout=LOCK_TIMEOUT if timeout is None else timeout):
            raise BrokerError("account busy")
        try:
            yield
        finally:
            lock.release()

    def seal_credentials(self, account_id, email, password):
        if not account_id or not email or not password:
            raise Denied("credential context required")
        return self._box.seal({"email": email, "password": password}, purpose="credential", account_id=account_id)

    def seal_cookies(self, account_id, cookies):
        self._jar(cookies)
        return self._box.seal(cookies, purpose="cookie", account_id=account_id)

    @staticmethod
    def _jar(cookies):
        if not isinstance(cookies, list) or not cookies:
            raise SessionExpired("session unavailable")
        jar = httpx.Cookies()
        seen = set()
        for c in cookies:
            if not isinstance(c, dict) or set(c) != {"name","value","domain","path"}:
                raise Denied("invalid cookie metadata")
            name, value, domain, path = (c[k] for k in ("name","value","domain","path"))
            if (not isinstance(name, str) or not re.fullmatch(r"[A-Za-z0-9_!#$%&'*+.^`|~-]+", name)
                or not isinstance(value, str) or not value or any(ord(ch) < 33 or ord(ch) > 126 or ch in ';,"\\' for ch in value)
                or domain != "www.easyboss.com" or not isinstance(path,str) or not path.startswith("/")
                or any(ord(ch) < 33 or ord(ch) > 126 for ch in path) or (name,path) in seen):
                raise Denied("invalid cookie metadata")
            seen.add((name,path))
            jar.set(name, value, domain=domain, path=path)
        return jar

    def _xhr(self, cookies, method, path, query=None, body=None):
        ReadGuard.check(method, path, query, body)
        jar = self._jar(cookies)
        try:
            with network_budget(self), httpx.Client(cookies=jar, transport=self._transport, trust_env=False, follow_redirects=False, timeout=HTTP_TIMEOUT) as client:
                with client.stream(method, ORIGIN + path, headers={"Accept":"application/json"}) as response:
                    check_rate_limit(status=response.status_code,retry_after=response.headers.get("Retry-After"))
                    if response.status_code in (401, 403):
                        raise SessionExpired("session rejected")
                    if response.status_code != 200:
                        raise BrokerError("upstream HTTP failure")
                    if "application/json" not in response.headers.get("content-type", "").lower():
                        raise BrokerError("unexpected upstream content")
                    raw = bytearray()
                    for chunk in response.iter_bytes():
                        raw.extend(chunk)
                        if len(raw) > MAX_BYTES:
                            raise BrokerError("upstream response too large")
                    result = json.loads(raw)
        except BrokerError:
            raise
        except Exception:
            raise BrokerError("upstream request failed") from None
        if isinstance(result,dict):
            check_rate_limit(data=result)
        if isinstance(result, dict) and session_expired_response(result):
            raise SessionExpired("session rejected")
        if not isinstance(result, dict) or result.get("result") is not True:
            raise BrokerError("upstream application failure")
        return result

    def _identity(self, context, cookies, source):
        response = self._xhr(cookies, "GET", IDENTITY)
        upstream_id = response.get("accountId")
        email = response.get("email")
        if (isinstance(upstream_id, bool) or not isinstance(upstream_id, (str,int)) or not str(upstream_id).strip()
            or not isinstance(email, str) or email.strip().casefold() != context.login_email.strip().casefold()
            or (context.upstream_id is not None and str(upstream_id) != context.upstream_id)):
            raise IdentityMismatch("upstream identity mismatch")
        return VerifiedIdentity(context.account_id, str(upstream_id), source)

    def verify_easyboss_login(self, context, *, cookie_ciphertext=None, credential_ciphertext=None, require_fresh_password=False, lock_timeout=None):
        """Return verified identity and encrypted cookie; never plaintext.
        Only explicit session rejection triggers fallback. Mismatch/network error fails closed.
        """
        with self._locked(context.account_id, timeout=lock_timeout):
            return self._verify_easyboss_login_locked(context, cookie_ciphertext=cookie_ciphertext,
                credential_ciphertext=credential_ciphertext, require_fresh_password=require_fresh_password)

    def _verify_easyboss_login_locked(self, context, *, cookie_ciphertext=None,
                                      credential_ciphertext=None, require_fresh_password=False):
        """Caller already owns the account lock; do not recursively acquire it."""
        if cookie_ciphertext is not None and not require_fresh_password:
            cookies = self._box.open(cookie_ciphertext, purpose="cookie", account_id=context.account_id)
            try:
                return self._identity(context, cookies, "cookie"), cookie_ciphertext
            except SessionExpired:
                pass
        if credential_ciphertext is None:
            raise SessionExpired("session unavailable")
        cred = self._box.open(credential_ciphertext, purpose="credential", account_id=context.account_id)
        if not isinstance(cred,dict) or set(cred) != {"email","password"} or cred["email"] != context.login_email or not isinstance(cred["password"],str) or not cred["password"]:
            raise Denied("credential identity mismatch")
        try:
            cookies = self._form.authenticate(cred["email"], cred["password"])
        except FormUnavailable:
            raise FormUnavailable("reviewed login form contract unavailable") from None
        except BrokerError:
            raise
        except Exception:
            raise BrokerError("form authentication failed") from None
        identity = self._identity(context, cookies, "form")
        return identity, self.seal_cookies(context.account_id, cookies)

    def read_xhr(self, context, cookie_ciphertext, method, path, *, query=None, body=None):
        """Internal read binding returns only the minimal identity projection."""
        ReadGuard.check(method, path, query, body)
        if not context.upstream_id:
            raise Denied("verified account required")
        with self._locked(context.account_id):
            cookies = self._box.open(cookie_ciphertext, purpose="cookie", account_id=context.account_id)
            return self._identity(context, cookies, "cookie")
