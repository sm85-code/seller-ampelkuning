"""Foundation policies. No HTTP or OAuth token issuance in stage 1A."""
def may_manage_mcp(user):
    return bool(user.active and user.role == "super_admin")

def may_review_request(user):
    return may_manage_mcp(user)

def may_read_account(user, account, permissions=()):
    if not user.active or account.state != "active" or not getattr(account, "read_enabled", True):
        return False
    if user.role == "super_admin":
        return True
    if user.role == "account_admin":
        return account.owner_id == user.id
    if user.role == "staff":
        return any(p.user_id == user.id and p.account_id == account.id and p.permission == "read" for p in permissions)
    return False

def may_write_account(user, account, permissions=()):
    if not user.active or account.state != "active" or account.write_enabled is not True:
        return False
    if user.role == "super_admin":
        return True
    if user.role == "account_admin":
        return account.owner_id == user.id
    if user.role == "staff":
        return any(p.user_id == user.id and p.account_id == account.id and p.permission == "write" for p in permissions)
    return False
