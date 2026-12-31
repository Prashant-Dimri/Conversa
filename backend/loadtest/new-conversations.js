import http from 'k6/http';
import { check } from 'k6';

const api = (__ENV.API_URL || 'http://localhost:8080').replace(/\/$/, '');
const widgetKey = __ENV.WIDGET_KEY || 'demo-public-widget-key';
const origin = __ENV.WIDGET_ORIGIN || 'http://localhost:8080';

export const options = {
  scenarios: {
    new_conversations: {
      executor: 'constant-arrival-rate',
      rate: Number(__ENV.RATE || 20),
      timeUnit: '1s',
      duration: __ENV.DURATION || '1m',
      preAllocatedVUs: 25,
      maxVUs: 200,
    },
  },
  thresholds: { http_req_failed: ['rate<0.005'], http_req_duration: ['p(95)<300'] },
};

export default function () {
  const id = `${__VU}-${__ITER}-${Date.now()}`;
  const email = `visitor-${id}@example.com`;
  const response = http.post(`${api}/api/widget/${widgetKey}/sessions`,
    JSON.stringify({ name: `Visitor ${id}`, email, answers: { email, topic: 'Other' } }),
    { headers: { 'Content-Type': 'application/json', Origin: origin } });
  check(response, { 'conversation created': r => r.status === 200 });
}
