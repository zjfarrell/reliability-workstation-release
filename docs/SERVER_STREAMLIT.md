# Shared internal server (Streamlit app, being retired)

> The team deployment is now the React workstation: see [SERVER.md](SERVER.md). This guide covers the original Streamlit app until it is removed.

The repository supports a single application process on a company server, with project databases on local disk. Local mode remains the default and requires loopback binding. Server mode requires verified company sign-in, administrator-approved accounts and project membership. These controls are implemented; the company's actual identity provider, hostname, certificates, server sizing and live sign-in acceptance remain deployment inputs.

## Identity and access

Use Streamlit's supported [OpenID Connect connection](https://docs.streamlit.io/develop/concepts/connections/authentication). Its OIDC client verifies the provider response; the application then checks the exact issuer, subject, issuance time and expiry. The application limits a sign-in to one hour by default, configurable from one minute to eight hours. There is no fallback to anonymous server access and no trust in proxy-provided email headers. Every new account starts pending unless its verified subject is explicitly configured as an administrator.

Access uses the pair `(issuer, subject)`, stored as an opaque identity key. Email and display name are labels, never authorization keys. An approved account may create a project. Its creator becomes the owner. Owners can add owners and editors; editors can read, edit and export that project. The last owner cannot be removed. Server administrators are trusted operators and can access all registered projects. Administrator identities are managed by the operator's configuration; remove an administrator from that configuration before disabling their account.

Permission and account-status checks run on every storage operation, including callbacks, reads, reports, historical results and exports. Account expiry and permission revocation also clear the previous project's session data on the next rerun. An already downloaded file or content already displayed to a user cannot be recalled. Streamlit's generated media/download URLs are bearer references to already-generated exports, not independently authorized project APIs; do not treat sharing such a URL as a way to grant or revoke project membership. Evaluate this export behavior against company data policy during deployment acceptance. Do not expose static filesystem serving.

The central `access.sqlite3` registry stores accounts, memberships and access events. Project databases record the actor identity with saved revisions, completed results and reports inside the same transaction as the change. A failed audit insert rolls back the change. These are operational audit records, not a tamper-proof compliance ledger: a host administrator can modify the files. Imported ZIP audit records are historical, untrusted provenance; the registry records the verified importer separately. Archives cannot contain SQLite triggers or views, and importing one never imports server access grants.

## Configure and bootstrap

### Google Workspace

The deployment examples use Google Workspace. In a Google Cloud project owned by your company organization, configure the OAuth consent audience as **Internal**, then create an OAuth client of type **Web application**. Register `https://<company-hostname>/oauth2callback` as an authorized redirect URI, exactly matching the `redirect_uri` in the server secrets file. Use only `openid`, `email` and `profile` scopes. Follow [Google's OpenID Connect setup](https://developers.google.com/identity/openid-connect/openid-connect) and [consent configuration guide](https://developers.google.com/workspace/guides/configure-oauth-consent).

Keep `issuer = "https://accounts.google.com"` and `server_metadata_url = "https://accounts.google.com/.well-known/openid-configuration"`. Copy the client ID and client secret into the external secrets file; never commit them or paste them into chat. An email-domain suffix or Google's `hd` sign-in hint is not an access control. Restrict the Google OAuth audience to the organization and retain the application's explicit account approval and project membership checks.

The localhost demo runs in **Local mode**, so it intentionally has no login screen. In configured **server mode**, an unsigned visitor first sees **Sign in**, continues through Google, and returns to either administrator approval or their authorized projects. Real sign-in cannot be exercised until the company OAuth client, callback hostname and HTTPS endpoint exist. The steps below complete that setup; changing the examples alone does not enable authentication.

### Deployment steps

1. Create a confidential web application in the company's OIDC provider and register the exact HTTPS callback `https://<company-hostname>/oauth2callback`. Restrict provider admission to the intended tenant/company and apply its MFA and account lifecycle policies. Grant only the identity scopes required by the provider.
2. Copy `deploy/server.example.toml` to `/etc/reliability-workstation/server.toml` and `deploy/secrets.example.toml` to `/etc/reliability-workstation/secrets.toml`. Replace the issuer, metadata URL, callback and client credentials using the provider's values. Generate a random cookie secret with at least 32 characters. Keep credentials outside Git, project ZIPs and this application's backup; restrict access to the service account and administrators.
3. For first-time bootstrap, leave `admin_subjects = []`. With correctly configured OIDC, an account can sign in and register as pending but cannot open or create projects. From the server's trusted operator shell, inspect the verified registration:

   ```sh
   .venv/bin/python -m server_operations identities --root /var/lib/reliability-workstation
   ```

   Verify the person through the company's identity administration process, then place their exact OIDC subject in `admin_subjects`. Do not select an administrator merely because a submitted display name or email looks familiar. Restart the service and sign in again. Other engineers sign in once, then the administrator enables their accounts under **Project Settings → Server administration**.
4. Set `RELIABILITY_MODE=server`, `RELIABILITY_PROJECTS_DIR` to an absolute local-disk directory, and `RELIABILITY_SERVER_CONFIG` to the operator's identity-policy file. Use the Linux service example or the equivalent service manager on the chosen host. Authentication secrets can be supplied using `--secrets.files=/etc/reliability-workstation/secrets.toml`; other [Streamlit configuration options](https://docs.streamlit.io/develop/concepts/configuration/options) retain their normal precedence.

Existing project directories remain unassigned and invisible until an administrator explicitly adopts them under **Project Settings → Server administration**. Adoption assigns ownership to that administrator, who can then grant access. Perform a backup before moving existing local projects into the server directory. The first approved account with no accessible project receives an empty private project; the server does not automatically generate or share the local demonstration project.

## Reference host configuration

On POSIX hosts, the server rejects a data root readable or traversable by other host accounts. Set its owner to the service account and directory mode to `0700`; the systemd example creates private state/cache directories. Windows deployments require an equivalent service-account-only ACL verified by the operator.

`deploy/reliability-workstation.service` is a Linux/systemd example, not an installed service. It expects an operator-created `reliability-workstation` account, a read-only application checkout and locked runtime environment under `/opt/reliability-workstation`, configuration under `/etc/reliability-workstation`, local state under `/var/lib/reliability-workstation`, and a writable plotting cache under `/var/cache/reliability-workstation`. Install dependencies with `uv sync --locked --no-default-groups` during deployment, not at service startup. Keep the application and `.venv` readable but not writable by the service account.

The example limits the process to 4 GiB and two CPU cores, applies a private temporary directory and a restrictive file-creation mask, and restarts after failure. These are initial containment settings, not measured capacity commitments. A memory-limit kill loses uncommitted browser drafts and can interrupt a calculation; saved SQLite transactions must remain recoverable. Alert on restarts, failed backups, database errors and low free disk space. Change resource limits only after representative concurrent fits, imports, reports and reconnects have been measured.

Keep Streamlit bound to `127.0.0.1:8501`; publish only the TLS reverse proxy on the company network. `deploy/nginx.example.conf` supplies TLS, WebSocket forwarding, a 10 MiB request limit and a five-minute proxy timeout. Replace the example hostname and certificate paths and validate nginx configuration on the actual server. [nginx requires explicit WebSocket upgrade forwarding](https://nginx.org/en/docs/http/websocket.html). Match proxy limits to application upload limits. Firewall the backend port, and leave CORS and XSRF protection enabled. The template does not configure the company's firewall, DNS, certificate issuance or identity gateway.

Use one process/replica with local SQLite storage. Do not put the active databases on SMB/NFS or start multiple application replicas against the same directory. The registry serializes authorization changes and storage operations; expensive numerical calculations run outside that lock. Measure throughput before deciding whether to move to a separate database or calculation-worker service.

## Backup, restore and upgrade

Create a uniquely named backup to a restricted backup location:

```sh
.venv/bin/python -m server_operations backup \
  --root /var/lib/reliability-workstation \
  --destination /var/backups/reliability-workstation/backup-2026-10-04T120000Z.zip
```

The command holds the registry lock while taking SQLite online backups of the registry and every project, verifies database structure and historical references, and publishes a complete archive with SHA-256 checksums. All application writes must go through the server access layer. Stop any operator scripts that write directly to project databases before backup. Other application operations may wait while a large backup holds the lock, so schedule backups in a maintenance window if measured latency requires it. The command never overwrites a backup.

Run a restore drill into a new directory:

```sh
.venv/bin/python -m server_operations restore \
  /var/backups/reliability-workstation/backup-2026-10-04T120000Z.zip \
  --destination /var/lib/reliability-restore-drill
```

Restoration verifies archive paths, checksums, SQLite integrity, dataset references, saved-result identities, report references and project ownership before publishing the recovered directory. It refuses to overwrite an existing directory. The default expanded archive limit is 10 GiB. Checksums detect corruption; they do not authenticate an archive against a malicious replacement. Restore only company-controlled backups. Credentials and TLS keys require their own protected recovery process.

For cutover, stop the application, point the service at the verified recovered directory, and test owner/editor access, saved-result replay and PDF/HTML report retrieval before admitting engineers. Keep the original directory intact for rollback. For an upgrade, retain the old application revision and lockfile, take a verified backup, stop the service, install the new revision, and run acceptance tests before reopening access. Unknown registry schema versions fail closed. The new project audit table is additive; any later incompatible migration must have an explicit, tested migration/rollback procedure.

IT must set the backup frequency, off-host/encrypted copy, retention and recovery-time/data-loss targets. No destructive retention policy or scheduler has been installed by this change. Regularly repeat a restore on a separate directory or host; a successful ZIP creation alone is not evidence of recovery.

## Acceptance evidence and remaining deployment checks

Automated tests cover authorization on every exposed storage method, stale-session revocation, same-email/different-subject isolation, blocked unapproved identities, path/symlink escapes, concurrent writers, atomic audit failure, actual SQLite `SQLITE_FULL`, killed-writer rollback, consistent backup during writes and restoration of histories, results, reports and permissions. Streamlit AppTest exercises the UI after a mocked **verified** identity; it does not claim to test a live identity provider.

Before company rollout, complete a real sign-in/callback/logout/expiry test with the selected tenant, test two engineers with different memberships in separate browsers, confirm proxy/TLS and export behavior against company policy, and run a timed backup/restore drill on the actual host. Load-test the agreed engineer count and representative large projects. Numerical validation and engineering sign-off remain separate release criteria documented in [QUALITY.md](QUALITY.md).
