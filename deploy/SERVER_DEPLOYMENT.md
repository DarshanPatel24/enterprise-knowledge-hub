# Central-Server Deployment Runbook

Make the Enterprise Knowledge Hub reachable for domain colleagues at
`http://<HOSTNAME>:8501`, with seamless Windows single-sign-on, and have it
restart automatically after a reboot.

This runbook implements three decisions:

- **URL:** `http://<HOSTNAME>:8501` (machine name + port, no friendly DNS).
- **Resilience:** a Scheduled Task that starts the app at boot.
- **Access:** domain sign-in enforced by an IIS reverse proxy (Windows Auth).

## How it fits together

```
Colleague laptop (browser)
        │  http://<HOSTNAME>:8501   (Windows Auth / Kerberos SSO)
        ▼
IIS reverse proxy  :8501           (public, the only exposed port)
        │  proxy + WebSocket
        ▼
Streamlit  127.0.0.1:8502          (private)
        │  server-side httpx
        ▼
FastAPI backend  127.0.0.1:8000    (private)
        ├── SQL Server   (source of truth)
        ├── Qdrant       127.0.0.1:6333
        └── Ollama       127.0.0.1:11434
```

The browser only ever talks to IIS → Streamlit. The backend, Qdrant, and Ollama
stay loopback-only and are never exposed. Because `<HOSTNAME>` has no dots,
domain browsers automatically place it in the **Local Intranet** zone, which is
what makes the Windows sign-in silent (no prompt) on domain-joined machines.

## Files used by this deployment

| File | Purpose |
| --- | --- |
| `frontend/.streamlit/config.toml` | Binds Streamlit to `127.0.0.1:8502`, headless, proxy-safe. |
| `deploy/start-server.ps1` | Starts Ollama, Qdrant, backend (loopback), Streamlit headless; tracks PIDs. |
| `deploy/iis/web.config` | IIS reverse-proxy + WebSocket rule (→ `127.0.0.1:8502`). |
| `deploy/setup-server.ps1` | One-time: IIS features, ARR proxy, site + Windows Auth, firewall, startup task. |

## Prerequisites (on the central host)

1. The app already works locally: run `\.deploy.ps1 -Mode Setup` and confirm the
   smoke test passes and `http://localhost:8501` answers a question.
2. The host has a stable name and IP (static IP or DHCP reservation) and is set
   to **never sleep/hibernate**.
3. Install the two IIS modules that are **separate Microsoft downloads** (the
   setup script checks for them and stops with these links if missing):
   - URL Rewrite 2.1 — https://www.iis.net/downloads/microsoft/url-rewrite
   - Application Request Routing (ARR) 3.0 — https://www.iis.net/downloads/microsoft/application-request-routing

## Step 1 — Run the one-time server setup (elevated)

Open an **elevated** PowerShell in the repo root and run:

```powershell
.\deploy\setup-server.ps1 -ServiceAccountName 'DOMAIN\svc-ekh'
```

- `-ServiceAccountName` is the account the startup task runs as. Use a dedicated
  domain service account that (a) can read this repository and (b) has a SQL
  Server login if you use Windows-trusted database auth. You will be prompted
  for its password. Omit the parameter to run the task as `SYSTEM` instead.
- Optional: `-PublicPort 8501 -StreamlitPort 8502` (defaults shown).

The script installs IIS features, enables the ARR proxy, creates the
`EnterpriseKnowledgeHub` site on port 8501 with Anonymous OFF / Windows Auth ON,
adds a Domain-profile firewall rule for TCP 8501, and registers the
`EnterpriseKnowledgeHub-Startup` Scheduled Task.

## Step 2 — Start the app

```powershell
.\deploy\start-server.ps1
```

This launches the four services headless and bound to loopback. Logs are written
to `deploy/logs/*.out.log` and `deploy/logs/*.err.log`. Stop them with
`\.deploy\start-server.ps1 -Stop` (or `\.deploy.ps1 -Mode Stop`).

To verify the automatic restart, reboot the host with nobody logged in; the
Scheduled Task starts the services and IIS (a Windows service) starts the proxy.

## Step 3 — Verify

On the **host**:

```powershell
# 8501 public (IIS); the rest must show 127.0.0.1 only
Get-NetTCPConnection -State Listen |
  Where-Object LocalPort -in 8501,8502,8000,6333,11434 |
  Select-Object LocalAddress,LocalPort | Sort-Object LocalPort
```

Expect `0.0.0.0`/`::` (or the host IP) for **8501 only**; `127.0.0.1` for 8502,
8000, 6333, 11434.

From a **colleague's domain laptop**:

1. `ping <HOSTNAME>` resolves to the host.
2. Open `http://<HOSTNAME>:8501` → the chat loads with **no login prompt** (SSO).
3. Ask a question → answer returns with source, page, section, and confidence.
4. Confirm the private services are NOT reachable, e.g. browsing
   `http://<HOSTNAME>:8000/health` should fail/refuse.

If a laptop is prompted for credentials instead of silent SSO, add
`http://<HOSTNAME>` to the browser's Local Intranet sites (usually pushed by
Group Policy across the domain).

## Operations

- **Logs:** `deploy/logs/` (app) and `%SystemDrive%\inetpub\logs\LogFiles` (IIS).
- **Model warmup:** the first request loads the BGE-M3 and Ollama models;
  `OLLAMA_KEEP_ALIVE` keeps them resident between requests.
- **Both Ollama models** must be pulled on the host: `ollama pull qwen2.5` and
  `ollama pull qwen2.5vl` (the vision model powers image questions).
- **Full-text search (BM25):** run the updated `scripts/setup_db.sql` so the
  full-text index exists; otherwise BM25 degrades gracefully and only dense
  retrieval is used.
- **Knowledge refresh** stays offline: `\.deploy.ps1 -Mode Ingest` on the host.
- **Backups:** back up the SQL Server database (source of truth); Qdrant can be
  rebuilt by re-ingesting, or snapshot it too.
- **Updates:** `\.deploy\start-server.ps1 -Stop` → `git pull` →
  `\.deploy.ps1 -Mode Setup` (deps/migrations) → `\.deploy\start-server.ps1`.

## Security notes

- Only TCP 8501 is exposed, and only on the **Domain** firewall profile.
- The app stays **anonymous by design**: domain sign-in is enforced only at the
  proxy. The backend receives no user identity and applies no per-user RBAC at
  query time; classification remains ingestion-time metadata.
- **HTTP only:** Windows Integrated Auth tokens travel unencrypted on the wire.
  This is common and accepted on a trusted internal domain. To encrypt, add a
  TLS certificate to the IIS `8501` binding later (HTTPS); no app change needed.
