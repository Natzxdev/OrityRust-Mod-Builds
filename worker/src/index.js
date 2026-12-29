// Copyright © 2026 Natzxdev and Ority Team (https://github.com/Natzxdev/OrityRust-Mod-Builds)
// The door of the OrityRust mod store: takes a mod from a phone, hands it to GitHub Actions,
// and says how the build is going. Libraries and answers live in GitHub releases, never here.
// D1 binding: DB. Secret: GITHUB_TOKEN. Variable: REPO ("owner/name").

const MAX_MOD = 10 * 1024 * 1024;
const PER_ADDRESS_A_DAY = 5;
const PER_DAY = 30;
const DAY = 86400;
// A job older than this without an answer is lost: its row no longer blocks a new one.
const LOST_AFTER = 2 * 3600;
const ABI = "arm64-v8a";

const json = (value, status = 200) =>
  new Response(JSON.stringify(value), { status, headers: { "content-type": "application/json" } });
const refuse = (error, status) => json({ error }, status);

function github(env, url, init = {}) {
  return fetch(url, {
    ...init,
    headers: {
      authorization: `Bearer ${env.GITHUB_TOKEN}`,
      accept: "application/vnd.github+json",
      "user-agent": "orityrust-mod-store",
      ...init.headers,
    },
  });
}

// A public release asset as JSON, or null when it is not there.
async function asset(env, tag, name) {
  const response = await fetch(`https://github.com/${env.REPO}/releases/download/${tag}/${name}`, {
    headers: { "user-agent": "orityrust-mod-store" },
  });
  if (response.status === 404) return null;
  if (!response.ok) throw new Error(`GitHub answered ${response.status}`);
  return response.json();
}

async function table(env) {
  await env.DB.prepare(
    "CREATE TABLE IF NOT EXISTS jobs (job TEXT, build TEXT, created INTEGER, address TEXT, PRIMARY KEY (job, build))"
  ).run();
}

async function submit(request, env, url) {
  const build = url.searchParams.get("build") || "";
  const abi = url.searchParams.get("abi") || "";
  if (!/^[0-9a-f]{40}$/.test(build)) return refuse("That is not a build.", 400);
  if (abi !== ABI) return refuse("The mod store builds for arm64 phones only.", 400);
  if (Number(request.headers.get("content-length") || 0) > MAX_MOD) return refuse("That mod is too big.", 413);
  const body = await request.arrayBuffer();
  if (body.byteLength === 0 || body.byteLength > MAX_MOD) return refuse("That mod is too big or empty.", 413);
  // A zip starts with "PK".
  const head = new Uint8Array(body, 0, 2);
  if (head[0] !== 0x50 || head[1] !== 0x4b) return refuse("That is not a mod.", 400);

  const digest = await crypto.subtle.digest("SHA-256", body);
  const source = [...new Uint8Array(digest)].map((b) => b.toString(16).padStart(2, "0")).join("");
  const job = `${source.slice(0, 32)}.${abi}`;

  // Built already, or failed for good: the answer is on GitHub.
  if (await asset(env, `mods-${build}`, `${job}.json`)) return json({ job });
  const failed = await asset(env, `mods-${build}`, `${job}.failed.json`);
  if (failed?.settled) return json({ job });

  const builds = await asset(env, "store", "builds.json");
  if (!builds?.builds?.some((b) => b.build === build)) {
    return refuse("The mod store does not serve this OrityRust build yet.", 404);
  }

  await table(env);
  const now = Math.floor(Date.now() / 1000);
  const row = await env.DB.prepare("SELECT created FROM jobs WHERE job = ? AND build = ?").bind(job, build).first();
  // On its way (and not failed since): one run is enough.
  if (row && now - row.created < LOST_AFTER && !(failed && failed.at >= row.created)) return json({ job });

  const address = request.headers.get("cf-connecting-ip") || "unknown";
  const counts = await env.DB.prepare(
    "SELECT COUNT(*) AS everyone, SUM(address = ?) AS own FROM jobs WHERE created > ?"
  ).bind(address, now - DAY).first();
  if (counts.own >= PER_ADDRESS_A_DAY) return refuse("Your builds for today are used up. Try again tomorrow.", 429);
  if (counts.everyone >= PER_DAY) return refuse("The mod store's builds for today are used up. Try again tomorrow.", 429);

  const inbox = await github(env, `https://api.github.com/repos/${env.REPO}/releases/tags/inbox`);
  if (!inbox.ok) return refuse("The mod store is not set up yet.", 503);
  const { id } = await inbox.json();
  const upload = await github(
    env,
    `https://uploads.github.com/repos/${env.REPO}/releases/${id}/assets?name=${source}.hmod`,
    { method: "POST", headers: { "content-type": "application/octet-stream" }, body }
  );
  // 422: the same mod is there already (another build of the game asked for it).
  if (!upload.ok && upload.status !== 422) return refuse("The mod could not be sent to GitHub.", 502);

  const run = await github(env, `https://api.github.com/repos/${env.REPO}/actions/workflows/build.yml/dispatches`, {
    method: "POST",
    headers: { "content-type": "application/json" },
    body: JSON.stringify({ ref: "main", inputs: { build, source } }),
  });
  if (run.status !== 204) return refuse("GitHub did not start the build.", 502);

  await env.DB.batch([
    env.DB.prepare("INSERT OR REPLACE INTO jobs (job, build, created, address) VALUES (?, ?, ?, ?)")
      .bind(job, build, now, address),
    env.DB.prepare("DELETE FROM jobs WHERE created < ?").bind(now - 7 * DAY),
  ]);
  return json({ job });
}

async function status(env, build, job) {
  const done = await asset(env, `mods-${build}`, `${job}.json`);
  if (done) return json(done);
  await table(env);
  const row = await env.DB.prepare("SELECT created FROM jobs WHERE job = ? AND build = ?").bind(job, build).first();
  const failed = await asset(env, `mods-${build}`, `${job}.failed.json`);
  // A failure from before this run is the last run's.
  if (failed && (failed.settled || !row || failed.at >= row.created)) return json(failed);
  const seconds = row ? Math.floor(Date.now() / 1000) - row.created : null;
  if (seconds === null || seconds >= LOST_AFTER) return refuse("No such job.", 404);
  return json({ state: "building", seconds });
}

export default {
  async fetch(request, env) {
    try {
      const url = new URL(request.url);
      if (request.method === "POST" && url.pathname === "/v2/mod") return await submit(request, env, url);
      const found = url.pathname.match(/^\/v2\/mod\/([0-9a-f]{40})\/([0-9a-f]{32}\.arm64-v8a)$/);
      if (request.method === "GET" && found) return await status(env, found[1], found[2]);
      if (url.pathname.startsWith("/v1/")) {
        return refuse("This build service compiles native mods one by one only.", 404);
      }
      return refuse("No such thing here.", 404);
    } catch (error) {
      console.error(error);
      return refuse("The mod store had a problem. Try again later.", 500);
    }
  },
};
