// Direct backend probe: /auth/login -> /alert-skills -> /generate (tiny prompt)
const BASE = 'http://localhost:8000';
const out = (m) => console.log(m);

const login = await fetch(`${BASE}/auth/login`, {
  method: 'POST',
  headers: { 'Content-Type': 'application/json' },
  body: JSON.stringify({ email: 'dikshant.b@ciscientists.com', password: 'bhatia@770B2' }),
});
out(`login status=${login.status}`);
const loginBody = await login.json().catch(() => ({}));
const token = loginBody.access_token || loginBody.token;
out(`token present=${!!token}`);
if (!token) { out(JSON.stringify(loginBody).slice(0, 500)); process.exit(1); }
const H = { 'Content-Type': 'application/json', Authorization: `Bearer ${token}` };

const skills = await fetch(`${BASE}/alert-skills`, { headers: H });
out(`alert-skills status=${skills.status}`);
const skillsBody = await skills.text();
out(`alert-skills body=${skillsBody.slice(0, 800)}`);

const t0 = Date.now();
const gen = await fetch(`${BASE}/generate`, {
  method: 'POST', headers: H,
  body: JSON.stringify({ system: 'You are a test responder. Reply with exactly: PONG', user: 'ping' }),
});
out(`generate status=${gen.status} elapsed=${Date.now() - t0}ms`);
const genBody = await gen.text();
out(`generate body=${genBody.slice(0, 600)}`);
