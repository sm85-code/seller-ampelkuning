# SaaS foundation (PR 1)

Customer boundary: the existing account-admin User ID owns one or more EasyBoss accounts. Staff grants continue to be account/store/menu scoped, including existing Super Admin-created cross-account grants. No credentials or store ownership are migrated.

Migration 0009 adds service state, plans and trial configuration. Existing approved accounts retain `legacy` service access without an expiration; inactive unapproved owners without accounts are marked pending. New approved owners start a configurable 14-day trial (no payment). Additional account approval does not restart the trial. Service expiration is enforced on requests, not dependent on a cron job. Account authentication, approval and commercial status remain separate. Customers can log in after approval even if their service is expired or suspended, to view their own service information. Existing pre-approval login behavior is unchanged.

Super Admin can manage plans, configure trial duration, assign a plan, override modules per customer and set active/trial/grace/suspended/cancelled state. Active/grace/trial require an explicit future end date. Trial dates can be adjusted only while the stored status is trial. No automatic charge, invoice, or payment verification is implemented in this PR.

Optional modules (warehouse, inventory, purchasing, finance, ERP, automation) and sync are entitlement keys, not implementations. Standard keeps current Collect Box and report functionality. AI/MCP is deliberately not a delegatable entitlement and remains Super Admin only. Future module routes must enforce the same service entitlement check and existing ownership/scope checks. Actual sync and billing are later PRs.

Deploy only after CI and migration rehearsal on an isolated database. Back up production database before upgrading; do not downgrade data-bearing migration 0009 without a verified restore plan, since downgrade discards service metadata.
