# Load-test scripts

These scripts are included so the reviewer can run repeatable tests against the Compose stack. They have **not** been run in this build environment, so no performance result is claimed.

Install k6 and start the Compose stack. For a load-test run, raise the visitor session limit in `.env` before starting the stack; the default is intentionally low for normal use:

```dotenv
WIDGET_SESSION_LIMIT=1500
VISITOR_MESSAGE_LIMIT=30
```

Then run the scripts from the repository root:

```bash
# Keep 1,000 visitor WebSockets open for 10 minutes.
k6 run -e API_URL=http://localhost:8080 -e WIDGET_ORIGIN=http://localhost:8080 -e VUS=1000 -e DURATION=10m -e HOLD_SECONDS=600 backend/loadtest/chat.js

# Keep 50 staff WebSockets open for 10 minutes.
k6 run -e API_URL=http://localhost:8080 -e WIDGET_ORIGIN=http://localhost:8080 -e VUS=50 -e DURATION=10m backend/loadtest/staff.js

# Create 20 conversations per second.
k6 run -e API_URL=http://localhost:8080 -e WIDGET_ORIGIN=http://localhost:8080 -e RATE=20 -e DURATION=1m backend/loadtest/new-conversations.js

# Send 200 messages per second, reusing 500 visitor sessions.
k6 run -e API_URL=http://localhost:8080 -e WIDGET_ORIGIN=http://localhost:8080 -e RATE=200 -e SESSION_COUNT=500 -e DURATION=1m backend/loadtest/messages.js
```

The visitor WebSocket script creates one visitor session per virtual user during k6 setup, then each VU reuses that session. The staff script opens the requested number of staff connections to a seeded inbox conversation; the demo agent account must remain active and retain access to that inbox. The message test spreads requests across 500 conversations so the per-visitor rate limit does not block the target 200 messages/second. Run the tests separately to make their results easier to interpret. To test 1,000 visitors and 50 staff at the same time, combine the scenarios in one k6 script or run coordinated k6 processes.

Watch container CPU and memory, PostgreSQL connection usage, Redis latency, Nginx upstream errors and the k6 p95/error metrics. Run on the assignment's 8-vCPU / 16-GB machine. Record actual results here after the run:

| Test | Configuration | Result |
|---|---|---|
| Visitor WebSocket connections | 1,000 VUs for 10 minutes | Not measured in this environment |
| Staff WebSocket connections | 50 VUs for 10 minutes | Not measured in this environment |
| New conversations | 20 per second | Not measured in this environment |
| Message throughput | 200 messages/second | Not measured in this environment |
| REST p95 | Target under 300 ms | Not measured in this environment |
| Visitor-to-agent p95 | Target under 500 ms | Not measured in this environment |

Do not submit estimated or fabricated numbers as measured results.
