import http from 'k6/http';
import { check, sleep } from 'k6';

const api = (__ENV.API_URL || 'http://localhost:8080').replace(/\/$/, '');
const widgetKey = __ENV.WIDGET_KEY || 'demo-public-widget-key';
const origin = __ENV.WIDGET_ORIGIN || 'http://localhost:8080';

export const options = {
  scenarios: {
    messages: { executor: 'constant-arrival-rate', rate: Number(__ENV.RATE || 50), timeUnit: '1s', duration: __ENV.DURATION || '1m', preAllocatedVUs: 50, maxVUs: 500 },
  },
  thresholds: { http_req_failed: ['rate<0.005'], http_req_duration: ['p(95)<300'] },
};

export function setup() {
  const count = Number(__ENV.SESSION_COUNT || 500);
  const sessions = [];
  for (let i = 0; i < count; i += 1) {
    const email = `load-session-${i}@example.com`;
    const response = http.post(`${api}/api/widget/${widgetKey}/sessions`,
      JSON.stringify({ name: `Load visitor ${i}`, email, answers: { email, topic: 'Other' } }),
      { headers: { 'Content-Type': 'application/json', Origin: origin } });
    if (response.status === 200) sessions.push(response.json());
  }
  return sessions;
}

export default function (sessions) {
  if (!sessions || sessions.length === 0) return;
  const session = sessions[(__VU - 1) % sessions.length];
  const messageId = `load-${__VU}-${__ITER}`;
  const response = http.post(`${api}/api/widget/conversations/${session.conversation_id}/messages`,
    JSON.stringify({ body: 'Load test message', client_message_id: messageId }),
    { headers: { 'Content-Type': 'application/json', Authorization: `Bearer ${session.visitor_token}` } });
  check(response, { 'message accepted': r => r.status === 200 });
  sleep(0.1);
}
