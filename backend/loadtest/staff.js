import http from 'k6/http';
import ws from 'k6/ws';
import { check } from 'k6';

const api = (__ENV.API_URL || 'http://localhost:8080').replace(/\/$/, '');
const widgetKey = __ENV.WIDGET_KEY || 'demo-public-widget-key';
const origin = __ENV.WIDGET_ORIGIN || 'http://localhost:8080';

export const options = {
  scenarios: {
    staff_connections: {
      executor: 'constant-vus',
      vus: Number(__ENV.VUS || 50),
      duration: __ENV.DURATION || '10m',
    },
  },
  thresholds: { http_req_failed: ['rate<0.005'] },
};

export function setup() {
  const login = http.post(`${api}/api/auth/login`, JSON.stringify({
    email: __ENV.AGENT_EMAIL || 'agent@example.com',
    password: __ENV.AGENT_PASSWORD || 'Agent123!',
  }), { headers: { 'Content-Type': 'application/json' } });
  if (login.status !== 200) throw new Error(`Agent login failed: ${login.status}`);
  const staffToken = login.json().access_token;

  const email = `staff-load-${Date.now()}@example.com`;
  const session = http.post(`${api}/api/widget/${widgetKey}/sessions`, JSON.stringify({
    name: 'Staff websocket load visitor',
    email,
    answers: { email, topic: 'Other' },
  }), { headers: { 'Content-Type': 'application/json', Origin: origin } });
  if (session.status !== 200) throw new Error(`Visitor session failed: ${session.status}`);

  return { staffToken, conversationId: session.json().conversation_id };
}

export default function (data) {
  const wsUrl = api.replace(/^http/, 'ws')
    + `/api/ws/staff/${data.conversationId}?token=${encodeURIComponent(data.staffToken)}`;
  const response = ws.connect(wsUrl, {}, socket => {
    socket.on('open', () => socket.send(JSON.stringify({ type: 'typing' })));
    socket.on('message', () => {});
    socket.setTimeout(() => socket.close(), Number(__ENV.HOLD_SECONDS || 600) * 1000);
  });
  check(response, { 'staff websocket connected': result => result && result.status === 101 });
}
