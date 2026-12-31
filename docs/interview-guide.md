# Interview walkthrough and live-change preparation

This guide is written as speaking notes. Use the explanations in your own words rather than memorising every sentence.

## 1. Explain the project in 30 seconds

“I built a small live-chat support platform. A business adds one JavaScript snippet to its website. A visitor opens the widget, fills in a short form and starts a conversation. The chat is sent to an eligible online agent using round robin. The agent replies from a dashboard, and the visitor gets the reply live without refreshing the page. An admin can create website inboxes, manage agents and control which agent can access which inbox. I used FastAPI, PostgreSQL, Redis, WebSockets and Celery, and I run two API instances behind Nginx.”

## 2. Explain it in simple terms

Think of the product as three screens using one backend:

- **Visitor screen:** The small chat box on a website. It asks for the visitor's name and the fields configured by the admin. It sends and receives messages.
- **Agent screen:** The support team's inbox. Agents see chats they are allowed to handle, reply to visitors, change chat status and transfer chats.
- **Admin screen:** The control room. Admins create inboxes, decide which websites can load each widget, add agents, set inbox access and edit the visitor form.

The backend is the common middle layer. It checks permissions, stores conversations and messages, chooses an agent and sends live events.

## 3. Main flow to draw on a whiteboard

```text
Visitor website
    |
    | loads one widget.js file
    v
Chat widget (browser)
    |
    | REST: load config / submit visitor form / send message
    | WebSocket: receive live message / send typing event
    v
Nginx load balancer
    |
    +-------------------+
    |                   |
    v                   v
FastAPI instance 1   FastAPI instance 2
    |                   |
    +--------+----------+
             |
       PostgreSQL  <--- permanent data
             |
          Redis    <--- pub/sub, presence, rate limits
             |
      Celery worker ------> Mailpit / SMTP

Admin / Agent React dashboard
    |
    +--- REST + WebSocket through Nginx
```

### What the arrows mean

**Browser to Nginx:** The browser sends HTTP requests and opens a WebSocket. Nginx chooses one of the two API containers.

**FastAPI to PostgreSQL:** The API stores the visitor, conversation, assignment, message and staff activity. The message is committed before the API says it was accepted.

**FastAPI to Redis:** The API publishes a message event. Redis sends that event to both API instances. Redis also holds short-lived agent presence keys and rate-limit counters.

**Redis to FastAPI instances:** Each API process listens to the same chat event channel. It only sends an event to WebSockets connected to that process.

**FastAPI to Celery:** When a conversation is resolved and the visitor gave an email address, the API queues a transcript-email task. The web request does not wait for the email to be sent.

**Celery to Mailpit:** The worker creates the transcript email and sends it through SMTP. Mailpit catches it locally so the demo does not need a real mail account.

## 4. Walk through the code in this order

| Order | File | What to explain |
|---|---|---|
| 1 | `backend/app/main.py` | FastAPI app, routers, Redis connection and pub/sub listener startup |
| 2 | `backend/app/models.py` | Main database tables and relationships |
| 3 | `backend/app/security.py` | Argon2 password hashes, staff JWT and visitor token |
| 4 | `backend/app/dependencies.py` | Staff authentication and inbox permission checks |
| 5 | `backend/app/routers/widget.py` | Public widget config, form validation, visitor sessions and visitor messages |
| 6 | `backend/app/assignment.py` | Round robin, max open chats and waiting queue |
| 7 | `backend/app/routers/conversations.py` | Staff replies, status, transfer, typing and WebSocket auth |
| 8 | `backend/app/realtime.py` | Redis pub/sub and local WebSocket broadcast |
| 9 | `backend/app/worker.py` | Transcript email task and retry logic |
| 10 | `web/widget.js` | Small independent widget, safe text rendering and reconnect handling |
| 11 | `dashboard/src/App.jsx` | Login, inbox list, agent chat view and admin controls |

Do not start by reading every file from top to bottom. Start with the request path and open the relevant function when the interviewer asks about a feature.

## 5. Important technical explanations

### Why use both PostgreSQL and Redis?

PostgreSQL is the permanent store. If Redis restarts, messages and conversations are still there. Redis is used for fast event delivery between backend processes, temporary presence information and rate limits. I also mirror the round-robin cursor in Redis for visibility, but PostgreSQL is the source of truth for the assignment decision.

### How can the visitor and agent be connected to different API instances?

A WebSocket stays connected to the API instance that accepted it. If the visitor connects to instance 1 and the agent connects to instance 2, a normal in-memory Python list cannot reach both clients. So each API instance subscribes to the same Redis pub/sub channel. When a message is saved, the API publishes an event. Instance 1 sends it to its visitor socket; instance 2 sends it to its agent socket.

### Why save a message before publishing it?

Redis pub/sub is meant for live notification, not permanent storage. I save the message in PostgreSQL first. After it commits, I publish the notification. If Redis is temporarily unavailable, the API can still confirm that the message is stored. When a client reconnects, it asks PostgreSQL for the history.

### How do you avoid duplicate messages?

The browser creates a UUID called `client_message_id` for each outgoing message. The database has a unique constraint on conversation ID plus client message ID. If the browser retries the same request, the API returns the existing message instead of inserting a second one.

### How does the round robin work?

1. The API locks the inbox row using `SELECT ... FOR UPDATE`.
2. It locks the conversation row and checks that another request has not already assigned it.
3. It locks eligible agent rows in a stable order. This also protects an agent's capacity if they work across multiple inboxes.
4. It checks online status, Redis presence, inbox access and the current open-chat count.
5. It chooses the eligible agent immediately after the last assigned agent.
6. It writes the assignee and cursor, then commits.

The locks matter because both API instances share PostgreSQL. Requests for the same inbox serialize on its row, and assignments in different inboxes still serialize when they compete for the same agent's last available slot. If no agent is eligible, the conversation stays unassigned. When an agent comes online or frees capacity, the waiting queue is checked again.

### What does `SELECT FOR UPDATE` prevent?

Suppose two new conversations arrive at almost the same time. Without a lock, both API processes could read the same last-assigned agent and choose the same next agent. The inbox row lock serializes that decision. It is a database lock, so it works across both containers, not just within one Python process. The conversation is re-checked after the lock is acquired, so two queue workers that loaded the same waiting row cannot overwrite one another. Agent rows are also locked in a stable order to protect chat capacity across different inboxes.

### How are visitor sessions isolated?

The public widget key only identifies an inbox. It is not a login credential. When a visitor starts a chat, the API creates a signed JWT containing that conversation ID and returns it to the browser. The database stores only a hash of the token. Every visitor history/message request checks both the token signature and that the token belongs to the requested conversation. Guessing another conversation UUID is not enough.

### How are agent permissions enforced?

A staff JWT identifies the staff account and role. For each REST request and WebSocket connection, the backend loads the staff account and checks whether the staff member is an admin, has all-inbox access or has a row in `inbox_access` for that inbox. The frontend hiding a button is not relied on for security.

### How does XSS protection work?

The widget inserts visitor and agent message bodies using `textContent`, not `innerHTML`. React escapes text values when it renders them. A message containing `<script>` should therefore appear as ordinary text, not execute as HTML.

### Why include polling when there are WebSockets?

WebSockets provide the normal live path. The browser also reloads history periodically as a recovery path. Redis pub/sub is not durable; the polling/history path means a message saved during a brief Redis interruption can still appear without the visitor losing it.

### How does transcript email work?

The API records a unique transcript-delivery row and queues a Celery task. A worker loads the conversation and messages, formats an email and sends it over SMTP. The task retries SMTP errors. The local Mailpit service captures the mail for the demo.

Be precise about the delivery guarantee: the database prevents normal repeat task submissions and the worker checks the sent state. SMTP itself cannot guarantee mathematical exactly-once delivery if the worker crashes after SMTP accepts the email but before the database records success. A production provider with an idempotency key is stronger.

## 6. Questions an interviewer is likely to ask

**Q1. Why did you choose FastAPI?**

It supports async endpoints, Pydantic request validation, dependency injection and WebSockets. That fits a chat API where many clients keep connections open and requests should validate input consistently.

**Q2. Why are the database calls async?**

The API can wait for network I/O without blocking the event loop. It is useful when many connections are waiting on PostgreSQL or Redis. It does not make CPU-heavy code faster by itself.

**Q3. Why use two API containers instead of two Uvicorn workers?**

The assignment explicitly wants multiple backend instances behind a load balancer. Two containers make the cross-instance test visible: each instance has its own memory and WebSocket connections, while PostgreSQL and Redis are shared.

**Q4. Can you store active WebSockets in a Python dictionary?**

Only for sockets connected to the current process. That dictionary is used for local delivery, but Redis pub/sub is what connects the API processes.

**Q5. What if Redis goes down?**

Messages remain in PostgreSQL. The Redis listener retries its subscription, the API's publisher handles a temporary failure, and clients reload history. Live push may be delayed while Redis recovers.

**Q6. What if PostgreSQL goes down?**

The API cannot safely accept and acknowledge a new message because durable storage is unavailable. It should return an error and let the client retry using the same message ID after the database is healthy.

**Q7. What if all agents are offline?**

The conversation is created with no assignee. When an eligible agent changes status to online, the backend checks unassigned conversations in that agent's inboxes and assigns them in creation order.

**Q8. What if one agent has reached the maximum number of open chats?**

That agent is skipped for new assignments. The next eligible agent is considered. When a conversation is resolved or transferred away, the waiting queue is checked again.

**Q9. Does round robin guarantee equal distribution?**

It distributes equally while the eligible agent set remains stable and their capacity is not reached. If agents have different capacities or go offline during the test, the result will naturally differ. The fairness test should use ten agents with the same capacity and status.

**Q10. Why not use Redis alone for round robin?**

A Redis counter can work, but assignment and conversation persistence then need a carefully coordinated atomic workflow. Here the database transaction owns the conversation and its assignment, so locking the inbox row keeps the decision close to the data it changes. Redis stores a mirror of the cursor, not the source of truth.

**Q11. What is the difference between CORS and the Origin allowlist?**

CORS controls which browser origins are allowed to read a response. It is not authentication. The widget API separately checks the request's Origin against the inbox's configured allowlist on the server.

**Q12. Why is a public widget key safe to expose?**

It is an identifier, not a secret. It only locates the inbox configuration. It cannot log in as a staff member or read another visitor's chat. The visitor gets a separate signed conversation token.

**Q13. How do you avoid SQL injection?**

All database queries use SQLAlchemy expressions and bound parameters. I do not concatenate visitor input into SQL strings.

**Q14. Why use Argon2 for passwords?**

Argon2 is a password hashing algorithm designed to be expensive to brute-force. I store the output hash, never the raw password, and verify a login against that hash.

**Q15. What is the difference between `open`, `pending` and `resolved`?**

Open is an active conversation. Pending means it is waiting for follow-up but still counts against the assigned agent's open-chat limit. Resolved means the conversation is finished; a new message can reopen it.

**Q16. Why is the worker separate from FastAPI?**

Email is slower and can fail independently. The API only creates the delivery record and enqueues a job. Celery workers process it and retry failures without keeping the visitor's request open.

**Q17. Why not push full message content through Redis?**

The message is already stored in PostgreSQL. The event contains the message data needed by connected clients, but Redis is only a delivery channel; clients can always fetch the canonical message from the database.

**Q18. How would you handle 10,000 WebSockets?**

First run a representative load test and profile. I would check file-descriptor limits, Nginx and Uvicorn connection limits, Redis event throughput, database connection pool size, CPU and memory. Then scale API instances horizontally, keep database work out of the WebSocket receive loop, and consider a dedicated WebSocket gateway if the API workload requires it.

**Q19. Why do you use a client message ID and also a server UUID?**

The server UUID identifies the stored message. The client message ID is an idempotency key from the browser so a retry of the same logical message does not create a new row.

**Q20. What did you not prove yet?**

The Docker stack and the k6 scripts are included, but this environment did not have Docker or k6, so I have not measured the assignment's 1,000 sustained connections or 200 messages/second. I would run those tests on the target 8-vCPU/16-GB machine and record the actual p95 and error rate rather than guessing.

## 7. Live code changes the interviewer may ask for

Use the file names below to navigate quickly. For each change, explain the rule first, then make the smallest change, and test the affected endpoint or helper.

| Interviewer asks... | Where to change it | What to do |
|---|---|---|
| “Change the maximum message length to 1,000 characters.” | `backend/app/config.py`, `backend/app/schemas.py`, dashboard/widget input limits | Set `MAX_MESSAGE_LENGTH=1000` in settings and keep the browser input limit consistent. |
| “Make the greeting different for one website.” | Admin inbox update API / `inboxes.greeting` | Update only that inbox's greeting. The widget loads it from `/api/widget/{key}/config`, so no widget rebuild is needed. |
| “Add a required company field.” | Admin pre-chat JSON editor, `validation.py` | Add `{ "name":"company", "label":"Company", "type":"text", "required":true }`; server validation enforces it. |
| “Make email optional.” | Admin form JSON / `inboxes.form_fields` | Set the email field's `required` value to `false`; the visitor's top-level email is still used for transcript delivery when supplied. |
| “Add a new dropdown option.” | Admin form JSON | Add the option to `options`; the widget renders the current options and the API validates against them. |
| “Turn auto-assignment off for one site.” | `PATCH /api/inboxes/{id}` | Set `auto_assign=false`. New chats stay unassigned for manual handling. |
| “Set the max open chats to 20 for an agent.” | `PATCH /api/agents/{id}` | Send `{ "max_open_chats": 20 }`; assignment reads that database field. |
| “Do not assign chats to busy agents.” | `backend/app/assignment.py` | Keep the eligibility filter as `Staff.status == "online"`; busy and offline are excluded. |
| “Use the least-loaded agent instead of round robin.” | `backend/app/assignment.py` | Keep the same lock and eligibility checks, then choose the agent with the lowest open-chat count; use agent ID as a stable tie-breaker. |
| “Give priority chats to the next available agent.” | `models.py`, `assignment.py`, widget/admin schemas | Add a priority field, order the waiting queue by priority then creation time, and keep the inbox row lock. |
| “Do not allow transfer to an offline agent.” | `backend/app/routers/conversations.py` | Before transfer, check `target.status == "online"` and reject otherwise. |
| “Do not allow agents to transfer to admins.” | `conversations.py` transfer endpoint | Check target role and return 403 if it is admin and the current user is an agent. |
| “Let agents only see their own chats.” | `conversations.py` list endpoint | Enforce `assigned_to_id == staff.id` in the server query; do not rely on a frontend filter. |
| “Allow an admin to see all chats.” | `dependencies.py` and conversation queries | Admin bypasses inbox restrictions; this is already implemented. |
| “Change the visitor session lifetime to one day.” | `backend/app/security.py` | Change the `timedelta(days=7)` in `create_visitor_token` to one day. |
| “Block a visitor from sending to a resolved conversation.” | `backend/app/routers/widget.py` | Check `conversation.status == "resolved"` and return 409 before inserting the message. |
| “Increase the login rate limit.” | `.env` / `backend/app/config.py` | Set `LOGIN_ATTEMPT_LIMIT` to a higher value and explain the brute-force trade-off. |
| “Change the staff JWT lifetime to four hours.” | `.env` / `config.py` | Set `JWT_EXPIRE_MINUTES=240`; existing tokens expire naturally. |
| “Show only open chats by default.” | `dashboard/src/App.jsx` | Initialize `statusFilter` to `open`; API already accepts the status filter. |
| “Sort unassigned chats oldest first.” | `backend/app/routers/conversations.py` | Use `Conversation.created_at.asc()` for the unassigned filter; keep the normal order for other views. |
| “Load message history 50 at a time.” | `conversations.py`, `widget.py` | Add `before`/`limit` query parameters, cap limit at 100 and query messages in reverse order before returning them chronologically. |
| “Add a file attachment.” | `models.py`, widget and message routes | Store attachment metadata separately, upload to object storage, validate size/type, and send only an attachment ID in the message. Do not store arbitrary file bytes in Redis. |
| “Add a canned reply list.” | New table/API and `dashboard/src/App.jsx` | Store reusable staff reply templates and let the agent insert one into the composer before sending. |
| “Send a transcript to the support mailbox too.” | `backend/app/worker.py` | Add a configured CC or second recipient to the email. Keep email sending in the worker. |
| “Retry failed transcript emails later.” | `worker.py` and `TranscriptDelivery` | Keep Celery retry/backoff and add a scheduled task to scan old pending deliveries. |
| “Add an unread count per agent.” | `ConversationRead` model and conversation list query | The current code stores a last-read row per staff member, so each agent gets their own count. |
| “Make the widget button smaller.” | `web/widget.js` style block | Change launcher padding/font size; it is isolated in a shadow root so host website styles do not interfere. |
| “Change the widget colour.” | Inbox `theme_color` | Update the inbox; the widget reads the colour from server config. |
| “Make messages appear live on both backend instances.” | `backend/app/realtime.py` | Keep one Redis subscriber per API process and publish only after the database commit. |
| “What if Redis misses an event?” | `realtime.py`, widget and dashboard polling | History comes from PostgreSQL. Keep reconnect/history refresh, and do not treat pub/sub as the source of message data. |
| “What if two API instances assign at the same time?” | `assignment.py` | Keep the inbox `FOR UPDATE` lock and verify with a PostgreSQL integration test using concurrent requests. |

## 8. How to answer when asked to modify code live

A good sequence is:

1. Repeat the requested behaviour in one sentence so both people agree on the rule.
2. Identify whether it belongs in validation, API permission logic, database logic or frontend display.
3. Change the backend first for any security or business rule.
4. Add or update a test for the rule.
5. Update the frontend only after the backend behaviour is correct.
6. Explain the trade-off and what you would test next.

For example, if asked to “stop agents receiving more chats when they are at capacity”, point to the open-count query in `assignment.py`. Explain that it counts open and pending conversations assigned to each agent, compares that count with `max_open_chats`, and skips the agent when the limit is reached.

## 9. Simple definitions to remember

- **Inbox:** One website's support channel and widget settings.
- **Conversation:** One visitor's support chat.
- **Message:** One visitor or staff message inside a conversation.
- **Presence:** Whether an agent is available to receive new chats.
- **Round robin:** Rotate through eligible agents instead of always choosing the first one.
- **Pub/sub:** A publisher sends an event to a channel; all subscribers to that channel receive it.
- **WebSocket:** A persistent two-way connection so the server can push events without waiting for the browser to poll.
- **JWT:** A signed token that carries identity/role claims and an expiry time.
- **Idempotency key:** A client-generated ID that makes retries safe.
- **Row lock:** A database lock that makes competing transactions update one row one at a time.
- **Background job:** Work sent to another process so the API request can finish quickly.
- **p95 latency:** 95% of measured requests complete at or below that latency; it helps identify slow-tail behaviour.
