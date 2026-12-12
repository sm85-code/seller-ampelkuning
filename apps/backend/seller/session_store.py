"""DB-backed internal account session lifecycle; never serves pending/revoked accounts."""
from datetime import timezone
from sqlalchemy import select
from sqlalchemy.orm import Session as DBSession
from seller.models import EasyBossAccount, Session, StaffPermission, User, AuditLog, now
from seller.policy import may_read_account
from seller.easyboss import AccountContext, Denied, IdentityMismatch, SessionExpired, BrokerError
from seller.crypto import SecretError


class SessionStore:
    def __init__(self, engine, broker):
        self.engine = engine
        self.broker = broker

    def _access(self, db, actor_id, account_id):
        user = db.get(User, actor_id)
        account = db.scalar(select(EasyBossAccount).where(EasyBossAccount.id == account_id).with_for_update())
        if user is None or account is None or not account.upstream_id:
            raise Denied("account forbidden")
        grants = db.scalars(select(StaffPermission).where(StaffPermission.user_id == actor_id, StaffPermission.account_id == account_id)).all()
        if not may_read_account(user, account, grants):
            raise Denied("account forbidden")
        return account

    def verify(self, actor_id, account_id):
        """Verify existing approved connection, persist encrypted session atomically.
        A session mismatch disables the connection. No implicit account approval.
        """
        failure = None
        with DBSession(self.engine) as db, db.begin():
            account = self._access(db, actor_id, account_id)
            session = db.get(Session, account_id)
            ciphertext = session.cookie_ciphertext if session else None
            if session and session.expires_at:
                expiry = session.expires_at
                if expiry.tzinfo is None:
                    expiry = expiry.replace(tzinfo=timezone.utc)
                if expiry <= now():
                    ciphertext = None
            context = AccountContext(account_id, account.login_email, account.upstream_id)
            try:
                identity, encrypted = self.broker.verify_easyboss_login(context, cookie_ciphertext=ciphertext, credential_ciphertext=account.credential_ciphertext)
                if session is None:
                    session = Session(account_id=account_id, cookie_ciphertext=encrypted)
                    db.add(session)
                account.cookie_ciphertext = encrypted
                session.cookie_ciphertext = encrypted
                session.verified_at = now()
                if identity.source == "form":
                    session.expires_at = None
                outcome = "verified"
            except (IdentityMismatch, SecretError) as exc:
                account.state = "quarantined"
                account.cookie_ciphertext = None
                if session:
                    db.delete(session)
                failure = exc
                outcome = "quarantined"
            except SessionExpired as exc:
                account.state = "expired"
                account.cookie_ciphertext = None
                if session:
                    db.delete(session)
                failure = exc
                outcome = "expired"
            except BrokerError as exc:
                failure = exc
                outcome = "failed"
            db.add(AuditLog(actor_id=actor_id, account_id=account_id, operation="session_verify", outcome=outcome))
        if failure:
            raise failure
        return identity
