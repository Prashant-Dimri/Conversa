# Architecture overview

## Components

```mermaid
flowchart LR
    Visitor[Visitor website] -->|widget.js + REST| LB[Nginx load balancer]
    Agent[React admin / agent dashboard] -->|REST + WebSocket| LB
    LB --> API1[FastAPI instance 1]
    LB --> API2[FastAPI instance 2]
    API1 --> DB[(PostgreSQL)]
    API2 --> DB
    API1 <--> Redis[(Redis pub/sub + presence + rate limits)]
    API2 <--> Redis
    API1 -->|enqueue transcript| Queue[(Redis broker)]
    API2 -->|enqueue transcript| Queue
    Queue --> Worker[Celery worker]
    Worker --> DB
    Worker --> Mail[Mailpit / SMTP]
```

Nginx distributes HTTP requests across two FastAPI containers. WebSocket connections stay on the instance that accepted them. When an API stores a message, it commits to PostgreSQL first, then publishes a small event to Redis. Both API instances subscribe to the same Redis channel and deliver the event to their own local WebSocket connections. This is how a visitor on instance 1 can receive a reply from an agent on instance 2.

## New conversation flow

1. The widget loads its inbox configuration with its public widget key.
2. FastAPI checks that the request `Origin` is in the inbox allowlist and that the inbox is enabled.
3. The visitor submits the pre-chat form. The server validates required fields and dropdown values using the current database form definition.
4. The server creates a conversation and returns a signed, short-lived visitor token. Only a hash of that token is stored in PostgreSQL.
5. If auto-assignment is enabled, the API locks the inbox row, finds online agents with inbox access and spare capacity, and picks the next agent after the stored cursor. If none is eligible, it leaves the conversation unassigned.

## Message flow

1. Sender submits a message with a client message ID.
2. FastAPI authenticates the visitor token or staff JWT and checks inbox permission.
3. The message is committed to PostgreSQL. A repeated client message ID returns the existing message instead of creating a duplicate.
4. FastAPI publishes a message event to Redis. Each backend broadcasts it to its local sockets for that conversation.
5. On reconnect, the client asks for message history from PostgreSQL, then reconnects to the WebSocket.

## Round-robin consistency

`Inbox.last_assigned_agent_id` is the durable cursor. `SELECT ... FOR UPDATE` takes a row lock on the inbox before the eligible-agent list and cursor are read/changed. Requests handled by different API instances therefore serialize on the same PostgreSQL row. The database is the source of truth; Redis is used for pub/sub, presence hints and rate limiting. This keeps the assignment decision safe if a process restarts.

## Main tables

| Table | Purpose |
|---|---|
| `staff` | Admins and agents, password hash, role, presence and chat limit |
| `inboxes` | Website settings, origin allowlist, public key, form definition and round-robin cursor |
| `inbox_access` | Which agent can work in each inbox |
| `conversations` | Visitor identity, form answers, status, assignee and visitor-token hash |
| `messages` | Persisted visitor and staff messages, including client idempotency key |
| `activity_events` | Assignment, transfer, status and staff-reply events |
| `transcript_deliveries` | Background transcript delivery status and retry count |
| `conversation_reads` | Last-read time per staff member and conversation |

## WebSocket events

- `message`: `{ "type": "message", "message": { "id", "sender_type", "sender_id", "body", "created_at" } }`
- `assignment_changed`: `{ "type": "assignment_changed", "assigned_to_id", "assigned_to_name" }`
- `status_changed`: `{ "type": "status_changed", "status" }`
- `typing`: `{ "type": "typing", "sender_type", "staff_name?" }`

The browser sends `{ "type": "typing" }` to its authenticated socket. Message content itself uses REST so the server can validate, persist and deduplicate it before acknowledging it.

## Security notes

- The public widget key identifies an inbox only. It cannot access staff endpoints.
- Widget configuration, session creation, visitor history/messages and visitor WebSocket handshakes enforce the Origin allowlist on the server.
- A visitor token is signed and bound to one conversation ID. The database stores its SHA-256 hash; IDs alone do not grant access.
- Staff requests verify the JWT role and then check inbox access on the server. WebSocket handshakes repeat the same access check.
- User-provided message and form text is rendered with `textContent` in the widget and React's normal escaped text rendering in the dashboard.
- SQL is built with SQLAlchemy expressions, not string interpolation.
- Login, visitor session creation and visitor messages use Redis rate limits.

## Trade-offs and current limits

The inbox row lock serializes the round-robin cursor for one inbox. Agent rows are also locked in a stable order so two different inboxes cannot consume the same agent's last free chat slot at the same time. This is easy to reason about, though it adds database locking to assignment. For very high assignment rates, a dedicated assignment queue or a carefully designed Redis/DB atomic workflow could improve throughput. Redis pub/sub is live delivery, not durable storage; PostgreSQL is the source for message history after reconnect. SMTP cannot provide a mathematical exactly-once guarantee if a worker crashes after the mail server accepts an email but before the database records success. The task uses a unique delivery row and a sent-state check to avoid normal duplicate retries; production email providers with idempotency keys are preferable.
