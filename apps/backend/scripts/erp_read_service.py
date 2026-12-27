"""Run only as a separate explicitly provisioned local service.

Use a private scope JSON file containing account_id, token_sha256 and a shops
list (platform, easyboss_id, marketplace_id). The hash is SHA-256 of a separately
generated 256-bit hex service credential. Do not commit the file or credential.
Bind to loopback. No public route or automatic deployment.
"""
import argparse
from pathlib import Path

import uvicorn

from seller.auth import SecretBox, RealLoginBroker, make_engine
from seller.erp_read_service import create_app, load_scope


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("scope", type=Path)
    parser.add_argument("--port", type=int, default=8098)
    args = parser.parse_args()
    scope = load_scope(args.scope)
    app = create_app(make_engine(), RealLoginBroker(SecretBox.from_env()), scope)
    uvicorn.run(app, host="127.0.0.1", port=args.port, access_log=False)


if __name__ == "__main__":
    main()
