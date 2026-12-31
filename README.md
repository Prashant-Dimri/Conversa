# Live Chat Support Platform

A small self-hosted website chat system built for the Dignisys Python Full Stack Developer take-home assignment. It has a FastAPI backend, a React admin/agent dashboard, a standalone JavaScript widget, PostgreSQL, Redis, Celery, Nginx and Docker Compose.

The code is intentionally split into small modules so it is easy to walk through and change during a review call.

## 1. Run it locally

You need Docker Desktop (or Docker Engine with the Compose plugin) and a browser.

1. Copy `.env.example` to `.env`.
2. Change `JWT_SECRET`, `ADMIN_PASSWORD` and the PostgreSQL password before exposing the service outside your machine. When changing `POSTGRES_USER` or `POSTGRES_PASSWORD`, update both `DATABASE_URL` and `SYNC_DATABASE_URL` to match as well.
3. From the project folder, run:

   ```bash
   docker compose up --build
   ```

4. Open the dashboard at <http://localhost:8080/app/>.
5. Open the sample website at <http://localhost:8080/demo.html>.
6. Open Mailpit at <http://localhost:8025/> to see transcript emails after a conversation is resolved.

The first startup runs the Alembic migration and seeds the initial accounts and a demo inbox. The API docs are at <http://localhost:8080/docs>.

### Demo accounts

| Role | Email | Password |
|---|---|---|
| Admin | `admin@example.com` | `ChangeMe123!` |
| Agent | `agent@example.com` | `Agent123!` |

These are local demo credentials only. Change them in `.env` before using the service in a shared environment. The sample agent starts offline. Log in as the agent and switch the status to **Online** before opening a new visitor chat. When there is no online eligible agent, the conversation remains unassigned and is assigned when an agent comes online.

### Quick demo sequence

1. Log in as the admin and open the dashboard at a desktop width. The admin panel is on the right.
2. Open the demo website in another tab. Click **Chat with us**, complete the pre-chat form and send a message.
3. Log in as `agent@example.com` in a second browser or private window. Switch the agent status to **Online**.
4. Start a fresh visitor session on the demo page. The chat should be assigned to the demo agent.
5. Reply from the agent dashboard. The visitor widget should receive the message without a page refresh.
6. Use the transfer dropdown to transfer the conversation to an admin or another agent. Change the status to Pending or Resolved.
7. Resolve a conversation with a visitor email, then check Mailpit for the transcript.

The sample visitor session is stored in `sessionStorage`. To start a completely new visitor session, close the chat and clear the demo page's session storage, or use a private window.

## 2. What is included

| Assignment area | Implementation |
|---|---|
| Staff login | Admin/agent roles, Argon2 password hashes and JWT access tokens |
| Inbox management | Create, enable/disable and edit inbox settings; generated public widget key and copyable snippet |
| Website widget | Single `web/widget.js`, no React dependency on the host website; demo page included |
| Origin allowlist | Checked by the server for widget config, session creation, visitor history/messages and visitor WebSocket handshakes |
| Pre-chat form | Per-inbox JSON field configuration, fetched live by the widget; server validates required fields and dropdown options |
| Agent access | Per-inbox access mapping and all-inbox flag; API and WebSocket permissions checked on the server |
| Presence | Online, busy and offline status; Redis presence key refreshed by an agent heartbeat |
| Round robin | Eligible online agents only, access and max-open-chat checks, unassigned queue, PostgreSQL row lock per inbox |
| Live messages | WebSockets, Redis pub/sub across both API instances, message persistence before acknowledgement, client message IDs for deduplication |
| Recovery | Clients reload message history after reconnect; polling provides a fallback if a live event is missed during a Redis interruption |
| Transfer | Agent/admin transfer, inbox-access check and staff timeline event; admin transfer leaves the chat available to admins |
| Conversation status | Open, pending and resolved; resolved chats can be reopened |
| Staff activity | Assignment, transfer, status and first reply by a different staff member recorded in the timeline |
| Transcript email | Celery task sends transcript through Mailpit/SMTP with retry configuration and a unique delivery record |
| Infrastructure | Two FastAPI instances behind Nginx, PostgreSQL, Redis, worker, dashboard/widget host and Mailpit |
| Tests and load scripts | pytest suite and k6 scripts included |

## 3. Project structure

```text
live-chat-platform/
├── backend/
│   ├── app/
│   │   ├── routers/       # auth, inbox/admin, widget and conversation APIs
│   │   ├── assignment.py  # round-robin selection and queue processing
│   │   ├── dependencies.py# JWT and inbox permission checks
│   │   ├── models.py      # SQLAlchemy tables
│   │   ├── realtime.py    # Redis pub/sub and local WebSocket connections
│   │   ├── security.py    # Argon2, JWT and visitor session tokens
│   │   ├── validation.py  # origin and pre-chat form validation
│   │   ├── worker.py      # Celery transcript email task
│   │   └── main.py        # FastAPI app and startup/shutdown
│   ├── alembic/           # schema migration
│   ├── tests/             # pytest tests
│   └── loadtest/          # k6 scripts
├── dashboard/             # React admin and agent application
├── web/                   # standalone widget.js and demo.html
├── docs/architecture.md  # architecture and data flow
├── docs/interview-guide.md # walkthrough and live-change preparation
├── nginx/nginx.conf
├── docker-compose.yml
├── Dockerfile.web
└── .env.example
```

## 4. Important design decisions

### How cross-instance chat works

A WebSocket connection belongs to one API process. A visitor might connect to `api1` while the agent connects to `api2`. When a message is sent, the API first commits it to PostgreSQL. It then publishes an event to Redis. Both API processes subscribe to the same channel and push the event to any local sockets for that conversation. PostgreSQL remains the durable message history, so reconnecting clients reload messages even if a live pub/sub event was missed.

### How round robin avoids double assignment

The cursor (`last_assigned_agent_id`) is stored on the inbox row. Before choosing an agent, the API selects that inbox row with `SELECT ... FOR UPDATE`. Requests for the same inbox must wait for that row lock, including requests handled by the other API container. The API then checks active agents, online presence, inbox access and each agent's open-chat limit. The selected agent becomes the new cursor. Redis mirrors the cursor for visibility, but PostgreSQL is authoritative. If no one is eligible, the conversation remains unassigned.

### Why messages have a client ID

The widget and dashboard send a UUID as `client_message_id`. The database has a unique constraint on `(conversation_id, client_message_id)`. If the client retries after a timeout, the API returns the message that already exists instead of saving another copy.

### Why the widget key is not treated as authentication

The public key only locates an inbox. Session creation checks the request origin, inbox enabled state and rate limit. It issues a signed visitor JWT bound to that conversation, and only the hash is stored. Visitor history and message endpoints validate that token against the requested conversation. Staff endpoints require a staff JWT and a server-side inbox access check.

## 5. Run tests

The API integration tests use an in-memory SQLite database and a small Redis test double. Install the development requirements, then run:

```bash
cd backend
python -m venv .venv
# Windows: .venv\Scripts\activate
# macOS/Linux: source .venv/bin/activate
pip install -r requirements-dev.txt
python -m pytest -q
```

The tests cover login, agent inbox isolation, visitor token isolation, round-robin distribution, transfer permission checks and origin allowlisting. The integration test for concurrent assignment across real PostgreSQL processes should additionally be run against the Compose stack; SQLite does not exercise PostgreSQL row-lock behaviour.

## 6. Load test

The assignment asks for 1,000 sustained visitor WebSockets, 50 staff connections, 20 new conversations/second and 200 messages/second. The k6 scripts for each test are in `backend/loadtest/`. Follow `backend/loadtest/README.md` for the commands and temporarily increase `WIDGET_SESSION_LIMIT` in `.env` before the run. No benchmark numbers are included because this build environment did not have Docker or k6 available; the target figures have not been independently measured here.

## 7. API overview

FastAPI Swagger UI is available at `/docs`. Main endpoints:

| Method | Endpoint | Purpose |
|---|---|---|
| POST | `/api/auth/login` | Staff login |
| GET | `/api/me` | Current staff profile |
| GET / POST | `/api/inboxes` | List/create inboxes |
| PATCH | `/api/inboxes/{id}` | Update inbox settings or enable/disable |
| GET / PUT | `/api/inboxes/{id}/form` | Read/update pre-chat form |
| GET / POST | `/api/agents` | List/create agents (admin) |
| PATCH / DELETE | `/api/agents/{id}` | Update/deactivate an agent (admin) |
| GET | `/api/conversations` | List conversations with filters |
| GET | `/api/conversations/{id}` | Conversation, messages and staff timeline |
| POST | `/api/conversations/{id}/messages` | Staff reply |
| POST | `/api/conversations/{id}/transfer` | Transfer to agent/admin |
| PATCH | `/api/conversations/{id}/status` | Open, pending or resolved |
| GET | `/api/widget/{key}/config` | Public widget configuration |
| POST | `/api/widget/{key}/sessions` | Create a visitor session |
| GET / POST | `/api/widget/conversations/{id}/messages` | Visitor history and messages |
| WS | `/api/ws/staff/{id}` | Authenticated staff live events |
| WS | `/api/ws/visitor/{id}` | Authenticated visitor live events |

## 8. Known gaps and honest limitations

- The k6 scripts are supplied, but the 1,000-connection and 200-message/second targets have not been measured in this environment. Do not claim those targets are met until the tests have been run on the specified machine.
- Pre-chat form editing is a JSON editor in the admin panel rather than a drag-and-drop visual builder. Field types, order, required flags and options are still editable, and the widget reads updates live.
- Agent deletion is a soft deactivation so historical conversations retain the staff identity. Open conversations are unassigned and sent back through the waiting queue.
- WebSocket authentication currently sends the signed staff or visitor token in the connection query string. For a hardened public deployment, replace this with a short-lived, one-time WebSocket ticket to reduce the chance of credentials appearing in proxy or access logs.
- The transcript task retries SMTP errors and tracks one delivery row per conversation. Email protocols do not offer strict exactly-once delivery if the worker crashes after the SMTP server accepts the mail but before the database commit. A provider API with idempotency support is the stronger production option.
- Redis pub/sub is not the message store. If Redis is unavailable, messages remain saved in PostgreSQL and the clients refresh history as a fallback; live push can be delayed until Redis and the subscriber reconnect.
- This review build does not include attachments, canned replies, analytics reports or the optional AI bot.
- Production deployment still needs HTTPS, managed secrets, monitoring, backups, database pool tuning and a security scan such as OWASP ZAP.
