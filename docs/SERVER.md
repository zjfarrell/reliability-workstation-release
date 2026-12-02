# Team server

The React workstation can serve a team from one server. People open one HTTPS address and sign in with single sign-on (SSO). The workstation records who made each change.

```
browser ──HTTPS──▶ nginx ──auth_request──▶ oauth2-proxy ──OIDC──▶ SSO provider
                     │
                     └──HTTP, loopback──▶ workstation (Node) ──▶ Python engine, one process per calculation
                                              │
                                              └──▶ /var/lib/reliability-workstation (project files)
```

## How sign-in works

The workstation does not handle passwords or SSO tokens itself. The proxy signs people in and adds the verified user to each request it forwards:

- `X-Auth-Request-User`: the stable identity, recorded as the principal on every change;
- `X-Auth-Request-Email`;
- `X-Auth-Request-Preferred-Username`: the name shown in project history.

In server mode the workstation believes these headers only when both of these hold:

1. **The connection comes from the proxy.** That means loopback, or an address listed in `RELIABILITY_TRUSTED_PROXIES`.
2. **The secret matches, when one is set.** If `RELIABILITY_PROXY_SECRET` is set, the request must carry the same value in `X-Workstation-Proxy-Secret`.

Any other request gets 401. nginx sets every one of these headers itself, which replaces any value a browser sent.

The proxy secret protects against other accounts on the same host: without it, anything that can connect to the loopback port could claim to be anyone.

**Access.** Everyone the proxy lets in is an editor of every project. Limit who can sign in at the proxy, with `allowed_groups` or `email_domains` in oauth2-proxy. Per-project roles are not implemented yet.

**Host and origin checks.** The workstation also refuses:
- requests whose `Host` is not one of the `RELIABILITY_PUBLIC_ORIGIN` addresses;
- browser requests from any other origin.

**Response headers.** The production build is served with these headers:
- a Content Security Policy that allows only the workstation's own scripts;
- `X-Frame-Options: DENY`;
- `Referrer-Policy: no-referrer`;
- `nosniff`.

## Install

The service account owns only the data and cache directories. The application files are read-only to it.

1. **Prepare the host.** Install Node 22.13 or later, Python 3.12 or 3.13, `uv`, nginx and oauth2-proxy. Create the `reliability-workstation` system account.
2. **Install the application.** Check out a tagged revision at `/opt/reliability-workstation`, then run:
   ```sh
   npm ci
   npm run build
   npm prune --omit=dev
   uv sync --locked --no-dev
   ```
3. **Register the SSO client.** Register an OpenID Connect client with your SSO provider, with the redirect URI `https://<host>/oauth2/callback`. Then configure `deploy/oauth2-proxy.example.cfg` and limit sign-in to the team.
4. **Configure nginx.** Install `deploy/nginx-web.example.conf` and `deploy/nginx-workstation-proxy.conf`. Replace the host name, the certificate paths and the proxy secret.
5. **Configure the workstation.** Copy `deploy/workstation.env.example` to `/etc/reliability-workstation/workstation.env` with mode `0600`. Set the public origin and the same proxy secret.
6. **Start the service.** Install `deploy/workstation-web.service`, then run `systemctl enable --now workstation-web`.

### Check the installation

- [ ] Opening `https://<host>` sends you to the SSO sign-in page.
- [ ] After sign-in, your name shows in the header.
- [ ] A change shows your name in the project history.
- [ ] Calling the Node port directly with a made-up `X-Auth-Request-User` header returns 401:
  ```sh
  curl -H 'X-Auth-Request-User: someone' http://127.0.0.1:4173/api/project
  ```

## Settings

| Variable | Default | Meaning |
| --- | --- | --- |
| `RELIABILITY_MODE` | `local` | `server` requires proxy sign-in and serves the production build. |
| `RELIABILITY_PUBLIC_ORIGIN` | none | The addresses people open, comma-separated. Required in server mode. |
| `RELIABILITY_HOST`, `PORT` | `127.0.0.1`, `4173` | Where the workstation listens. Listening beyond loopback needs trusted proxies or a proxy secret. |
| `RELIABILITY_TRUSTED_PROXIES` | none | Proxy IP addresses allowed besides loopback. |
| `RELIABILITY_PROXY_SECRET` | none | At least 32 characters. nginx sends it in `X-Workstation-Proxy-Secret`. |
| `RELIABILITY_USER_HEADER`, `RELIABILITY_EMAIL_HEADER`, `RELIABILITY_NAME_HEADER` | oauth2-proxy names | Header names, for other proxies. |
| `RELIABILITY_WEB_DATA` | `.integration-data` | Project files. Must not be readable by other host accounts. |
| `RELIABILITY_MAX_PYTHON` | CPUs − 1 | Calculations running at once. |
| `RELIABILITY_MAX_QUEUED` | 32 | Calculations waiting. Beyond this, requests get 503 "busy". |
| `RELIABILITY_PYTHON` | `.venv/bin/python` | The Python that runs the engine. |

**Request limits:**
- Each calculation is stopped after three minutes.
- JSON requests are limited to 2 MB, and project backups to 100 MB. nginx's `client_max_body_size` must allow 110 MB.

## Storage

Each project is one append-only file under the data directory: `project.xitdb`, plus `projects/<id>/project.xitdb` for each project in the library. Every change appends a new revision, so history is complete.

**Run exactly one workstation process per data directory.** A lock file refuses a second process.

**Keep the data directory on local disk.** Network shares (SMB, NFS) are not supported.

In server mode the workstation refuses to start if other host accounts can read the data directory.

## Backup and restore

Backups can run while the service is up:

```sh
node --import tsx services/project-api/ops.ts backup /var/lib/reliability-workstation /var/backups/reliability-workstation/$(date -u +%Y%m%dT%H%M%SZ)
```

**What a backup does:**
- copies every project file;
- opens each copy to prove it reads, and copies again if a write was in progress;
- writes `manifest.json` with SHA-256 checksums.

**Restore** only into a new directory, after the backup has been verified:

```sh
node --import tsx services/project-api/ops.ts verify  /var/backups/reliability-workstation/<backup>
node --import tsx services/project-api/ops.ts restore /var/backups/reliability-workstation/<backup> /var/lib/reliability-restore
```

**Cut over to a restore:**
1. Stop the service.
2. Point `RELIABILITY_WEB_DATA` at the restored directory.
3. Start the service and check a project.
4. Keep the old directory until you are satisfied.

**The host's administrators decide:**
- backup frequency;
- off-host and encrypted copies;
- retention.

Repeat a restore drill on a separate directory regularly. A backup that has never been restored is not evidence of recovery.

Individual projects can also be exported and imported from the app: **Project → Export** and **Import backup**.

## Upgrade

1. Take a verified backup.
2. Stop the service.
3. Check out the new revision.
4. Run `npm ci`, `npm run build`, `npm prune --omit=dev` and `uv sync --locked --no-dev`.
5. Start the service and check a project.

To roll back, check out the previous revision. Restore the backup only if the new revision changed project files.

## Before rollout

These checks cannot be automated here. Do them on the real host with its administrators:

- [ ] **Sign-in lifecycle:** a real sign-in, sign-out and session expiry against the SSO provider.
- [ ] **Two people at once:** two people in separate browsers edit the same project and see each other's names in history.
- [ ] **Load:** the expected number of people running calculations at the same time, to size `RELIABILITY_MAX_PYTHON` and memory.
- [ ] **Recovery:** a timed backup and restore drill.
