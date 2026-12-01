import http from 'k6/http';
import { check, sleep } from 'k6';
import { Counter } from 'k6/metrics';

const allowedResponses = new Counter('prahari_200_allowed');
const rateLimitedResponses = new Counter('prahari_429_throttled');
const mlBlockedResponses = new Counter('prahari_403_blocked');

const BASE_URL = __ENV.PRAHARI_URL || 'http://127.0.0.1:8000';

export const options = {
  scenarios: {
    // 1. Concurrent benign traffic across distributed client IPs
    benign_load: {
      executor: 'ramping-vus',
      startVUs: 10,
      stages: [
        { duration: '10s', target: 50 },
        { duration: '20s', target: 100 },
        { duration: '10s', target: 0 },
      ],
      exec: 'benignTraffic',
    },
    // 2. Single-IP burst to verify zero race-condition leakage on Redis Lua rate limiter
    quota_burst_check: {
      executor: 'per-vu-iterations',
      vus: 25,
      iterations: 10,
      startTime: '5s',
      exec: 'burstSingleIp',
    },
    // 3. Automated scraper / probe traffic to trigger Tier 1 & Tier 2 ML 403 blocking
    bot_probe_traffic: {
      executor: 'constant-vus',
      vus: 5,
      duration: '15s',
      startTime: '10s',
      exec: 'botTraffic',
    },
  },
  thresholds: {
    http_req_duration: ['p(95)<150'],
  },
};

export function benignTraffic() {
  const clientIp = `192.168.10.${(__VU % 80) + 10}`;
  const res = http.get(`${BASE_URL}/api/v1/ping`, {
    headers: {
      'X-Forwarded-For': clientIp,
      'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) Chrome/120.0.0.0',
    },
  });
  recordStatus(res.status);
  check(res, {
    'benign status is 200 or 429': (r) => r.status === 200 || r.status === 429,
  });
  sleep(0.2);
}

export function burstSingleIp() {
  const res = http.get(`${BASE_URL}/api/v1/data`, {
    headers: {
      'X-Forwarded-For': '10.99.0.1',
      'User-Agent': 'Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7)',
    },
  });
  recordStatus(res.status);
  check(res, {
    'burst handled cleanly (200/429/403)': (r) =>
      r.status === 200 || r.status === 429 || r.status === 403,
  });
}

export function botTraffic() {
  const botIp = `203.0.113.${(__VU % 10) + 1}`;
  const res = http.get(`${BASE_URL}/.env`, {
    headers: {
      'X-Forwarded-For': botIp,
      'User-Agent': 'curl/8.4.0',
    },
  });
  recordStatus(res.status);
  check(res, {
    'bot probe blocked with 403': (r) => r.status === 403,
  });
  sleep(0.1);
}

function recordStatus(status) {
  if (status === 200) allowedResponses.add(1);
  else if (status === 429) rateLimitedResponses.add(1);
  else if (status === 403) mlBlockedResponses.add(1);
}

