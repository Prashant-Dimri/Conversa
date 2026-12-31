import http from 'k6/http';
import ws from 'k6/ws';
import { check } from 'k6';

const api = (__ENV.API_URL || 'http://localhost:8080').replace(/\/$/, '');
const widgetKey = __ENV.WIDGET_KEY || 'demo-public-widget-key';
const origin = __ENV.WIDGET_ORIGIN || 'http://localhost:8080';

export const options = {
  scenarios: {
    visitor_connections: {
      executor: 'constant-vus',
      vus: Number(__ENV.VUS || 100),
      duration: __ENV.DURATION || '2m',
    },
  },
  thresholds: {
    http_req_failed: ['rate<0.005'],
    http_req_duration: ['p(95)<300'],
  },
};

export function setup() {
  const count = Number(__ENV.VUS || 100);
  const sessions = [];
  for (let i = 0; i < count; i += 1) {
    const email = `load-${i}@example.com`;
    const response = http.post(
      `${api}/api/widget/${widgetKey}/sessions`,
      JSON.stringify({ name: `Load visitor ${i}`, email, answers: { email, topic: 'Other' } }),
      { headers: { 'Content-Type': 'application/json', Origin: origin } },
    );
    if (response.status !== 200) {
      throw new Error(`Could not create visitor session ${i}: ${response.status} ${response.body}`);
    }
    sessions.push(response.json());
  }
  return sessions;
}

export default function (sessions) {
  const data = sessions[__VU - 1];
  if (!data) return;
  const wsUrl = api.replace(/^http/, 'ws') + `/api/ws/visitor/${data.conversation_id}?token=${encodeURIComponent(data.visitor_token)}`;
  const response = ws.connect(wsUrl, { headers: { Origin: origin } }, (socket) => {
    socket.on('open', () => socket.send(JSON.stringify({ type: 'typing' })));
    socket.on('message', () => {});
    socket.setTimeout(() => socket.close(), Number(__ENV.HOLD_SECONDS || 600) * 1000);
  });
  check(response, { 'websocket connected': (r) => r && r.status === 101 });
}
