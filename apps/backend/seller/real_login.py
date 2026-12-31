"""Reviewed EasyBoss browser login and dedicated read-only identity POST.

Source: Gio abt/easyboss_login.py, browser_login and EasyBossSession.reauthorize.
No vault access or shared browser context. Stable accountId remains fail-closed.
"""
import json
from time import monotonic
from threading import Lock
from urllib.parse import urlsplit
import httpx
from seller.easyboss import (SessionBroker, BrokerError, SessionExpired, IdentityMismatch,
                             VerifiedIdentity, ORIGIN, IDENTITY, MAX_BYTES, session_expired_response, network_budget)

MESSAGES = {
    "login_rejected": "Login EasyBoss ditolak. Periksa email dan password.",
    "otp_required": "EasyBoss meminta OTP; aktivasi tidak dapat dilanjutkan.",
    "verification_code_required": "EasyBoss meminta kode verifikasi.",
    "captcha_required": "EasyBoss meminta CAPTCHA.",
    "form_changed": "Formulir login EasyBoss berubah.",
    "source_unavailable": "EasyBoss sementara tidak dapat dihubungi.",
    "rate_limited": "EasyBoss membatasi permintaan. Jangan coba ulang selama 60 menit.",
}
class LoginProblem(BrokerError):
    def __init__(self, code):
        self.code = code
        super().__init__(MESSAGES[code])

def allowed_url(url):
    u = urlsplit(url)
    return u.scheme == "https" and u.hostname in {"www.easyboss.com", "easyboss.com"} and u.port in (None, 443) and not u.username and not u.password

class BrowserForm:
    def authenticate(self, email, password):
        from playwright.sync_api import sync_playwright
        try:
            with sync_playwright() as pw:
                browser = pw.chromium.launch(headless=True, args=["--disable-dev-shm-usage"], timeout=5000)
                try:
                    ctx = browser.new_context(locale="id-ID", timezone_id="Asia/Jakarta", service_workers="block")
                    ctx.route("**/*", lambda route: route.continue_() if allowed_url(route.request.url) else route.abort())
                    page = ctx.new_page()
                    page.goto(ORIGIN + "/account/login.html", wait_until="domcontentloaded", timeout=8000)
                    if not allowed_url(page.url):
                        raise LoginProblem("form_changed")
                    try:
                        page.fill("#mobile-form-input, #login-name-input", email, timeout=3000)
                        page.fill("#password-form-input", password, timeout=3000)
                        page.locator(".login-btn:visible").first.click(timeout=3000, no_wait_after=True)
                    except Exception:
                        raise LoginProblem("form_changed") from None
                    # A bounded 10-second redirect/challenge window rather than
                    # another 60 seconds after navigation and form interaction.
                    for _ in range(40):
                        page.wait_for_timeout(250)
                        if not allowed_url(page.url):
                            raise LoginProblem("form_changed")
                        for selector, code in (("#login-address-verify-dialog", "otp_required"),
                                               ("#login-validate-dialog", "verification_code_required"),
                                               ("#aliyunCaptcha-window-popup, .aliyunCaptcha-sliding", "captcha_required"),
                                               ("text=/tooManyRequest|请求太频繁/", "rate_limited"),
                                               ("text=/密码错误|账号或密码错误|incorrect password|invalid credentials/i", "login_rejected")):
                            if page.locator(selector).first.is_visible():
                                raise LoginProblem(code)
                        if "login" not in page.url:
                            return [{"name": c["name"], "value": c["value"], "domain": "www.easyboss.com", "path": c["path"]}
                                    for c in ctx.cookies(ORIGIN) if c["domain"].lstrip(".") in {"easyboss.com", "www.easyboss.com"}]
                    raise LoginProblem("source_unavailable")
                finally:
                    browser.close()
        except LoginProblem:
            raise
        except Exception:
            raise LoginProblem("source_unavailable") from None

class RealLoginBroker(SessionBroker):
    def __init__(self, box, *, form_adapter=None, transport=None):
        super().__init__(box, form_adapter=form_adapter or BrowserForm(), transport=transport)
        self._cooldown = {}
        self._cooldown_lock = Lock()

    def _verify_easyboss_login_locked(self, context, **kwargs):
        key = context.login_email.casefold()
        with self._cooldown_lock:
            if self._cooldown.get(key, 0) > monotonic():
                raise LoginProblem("rate_limited")
        try:
            return super()._verify_easyboss_login_locked(context, **kwargs)
        except LoginProblem as exc:
            if exc.code == "rate_limited":
                with self._cooldown_lock:
                    self._cooldown[key] = monotonic() + 3600
            raise

    def _identity(self, context, cookies, source):
        jar = self._jar(cookies)
        try:
            with network_budget(self), httpx.Client(cookies=jar, transport=self._transport, trust_env=False,
                              follow_redirects=False, timeout=httpx.Timeout(5.0, connect=5.0)) as client:
                with client.stream("POST", ORIGIN + IDENTITY, data={}, headers={
                    "User-Agent": "Mozilla/5.0", "X-Requested-With": "XMLHttpRequest",
                    "Accept": "application/json", "Content-Type": "application/x-www-form-urlencoded"
                }) as res:
                    if res.status_code == 429:
                        raise LoginProblem("rate_limited")
                    if res.status_code in (401, 403):
                        raise SessionExpired("Sesi EasyBoss ditolak.")
                    if res.status_code != 200:
                        raise LoginProblem("source_unavailable")
                    raw = bytearray()
                    for part in res.iter_bytes():
                        raw.extend(part)
                        if len(raw) > MAX_BYTES:
                            raise LoginProblem("source_unavailable")
                    data = json.loads(raw)
        except BrokerError:
            raise
        except Exception:
            raise LoginProblem("source_unavailable") from None
        if not isinstance(data, dict):
            raise LoginProblem("source_unavailable")
        error = " ".join(str(data.get(k) or "") for k in ("result", "msg", "message", "errorCode", "error", "reason"))
        if str(data.get("code")) == "429" or "tooManyRequest" in error or "请求太频繁" in error:
            raise LoginProblem("rate_limited")
        if session_expired_response(data):
            raise SessionExpired("Sesi EasyBoss kedaluwarsa.")
        if data.get("result") != "success":
            raise LoginProblem("login_rejected")
        # Live contract (verified 2026-12-12): getAccountInfo returns top-level accountId plus the
        # account's registered email, which may legitimately differ from the login identifier
        # (login name, mobile or alias). A successful login with the submitted credential plus a
        # stable accountId is the identity proof; accountId must stay pinned once known.
        account = data.get("accountInfo", data)
        if not isinstance(account, dict):
            raise IdentityMismatch("Identitas EasyBoss tidak dapat diverifikasi.")
        upstream = account.get("accountId")
        if (isinstance(upstream, bool) or not isinstance(upstream, (str, int)) or not str(upstream).strip()
            or (context.upstream_id is not None and str(upstream) != context.upstream_id)):
            raise IdentityMismatch("Identitas EasyBoss tidak cocok atau tidak tersedia.")
        return VerifiedIdentity(context.account_id, str(upstream), source)
