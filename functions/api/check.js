// ClaimCheck live check. Nemotron 3.5 Super VL on Nebius Token Factory
// reads printed numbers only. Deterministic code applies the EU source of
// protein threshold with an explicit abstain zone. The API key lives only
// in the NEBIUS_TOKEN_FACTORY_API_KEY secret of this Pages project.
const MODEL = "nvidia/Nemotron-3.5-Super-VL";
const ZONE_LO = 11.0, ZONE_HI = 13.0;
const PRICE_IN = 0.30, PRICE_OUT = 0.90; // USD per 1M tokens, catalog
const MAX_BODY = 14_000_000;
const SESSION_LIMIT = 6; // live checks per client address per hour

const SYSTEM_PROMPT = `You read two photos of one packaged food.
Photo 1 is the front of the pack. Photo 2 is the nutrition table.
Report only what is printed. Do not calculate percentages. Do not judge.
- claim_text: the exact protein claim printed on the front, for example
  "source of protein" or "high protein", or null if none is printed.
- protein_per_100g: printed protein per 100 g (or per 100 ml), or null.
- energy_kcal_per_100g: printed energy in kcal per 100 g (or 100 ml), or
  null. If only kJ is printed, convert kcal = kJ / 4.184.
- protein_per_serving_g: printed protein per serving in grams, or null.
- energy_kcal_per_serving: printed energy kcal per serving, or null.
- serving_size_g: printed serving size in grams (1 oz = 28.35 g), or null.
- evidence_quotes: exact printed words for the numbers reported.
- readable: false if the nutrition table is too blurry or cropped to trust.
Never guess. JSON only.`;

const SCHEMA = {type: "object", properties: {
  claim_text: {type: ["string", "null"]},
  protein_per_100g: {type: ["number", "null"]},
  energy_kcal_per_100g: {type: ["number", "null"]},
  protein_per_serving_g: {type: ["number", "null"]},
  energy_kcal_per_serving: {type: ["number", "null"]},
  serving_size_g: {type: ["number", "null"]},
  evidence_quotes: {type: "array", items: {type: "string"}},
  readable: {type: "boolean"}},
  required: ["claim_text", "protein_per_100g", "energy_kcal_per_100g",
    "protein_per_serving_g", "energy_kcal_per_serving",
    "serving_size_g", "evidence_quotes", "readable"],
  additionalProperties: false};

const FORBIDDEN = ["safe to eat", "is healthy", "legally compliant", "guaranteed"];

export function decide(read) {
  if (!read || typeof read !== "object" || !read.readable)
    return {verdict: "abstain", reason: "unreadable", pct: null, route: null};
  let p = read.protein_per_100g, e = read.energy_kcal_per_100g, route = "per 100 g";
  if (p == null || !e) {
    p = read.protein_per_serving_g; e = read.energy_kcal_per_serving; route = "per serving";
  }
  if (p == null || !e || e <= 0 || p < 0)
    return {verdict: "abstain", reason: "insufficient", pct: null, route: null};
  const pct = 4 * p / e * 100;
  const base = {pct: Math.round(pct * 100) / 100, route, protein_g: p, energy_kcal: e};
  if (ZONE_LO <= pct && pct <= ZONE_HI)
    return {verdict: "abstain", reason: "zone", ...base};
  return {verdict: pct > ZONE_HI ? "meets" : "fails", reason: "outside_zone", ...base};
}

// Best effort per-isolate session cap plus a Cache API result cache keyed by
// the photo bytes, so repeat checks cost nothing.
const sessions = new Map();

async function sha256(text) {
  const buf = await crypto.subtle.digest("SHA-256", new TextEncoder().encode(text));
  return [...new Uint8Array(buf)].map(b => b.toString(16).padStart(2, "0")).join("");
}

function json(body, status = 200) {
  return new Response(JSON.stringify(body),
    {status, headers: {"Content-Type": "application/json"}});
}

export async function onRequestPost({request, env}) {
  if (!env.NEBIUS_TOKEN_FACTORY_API_KEY)
    return json({error: "Live checks are not switched on yet. The cached examples still work.",
                 stage: "config"}, 503);
  let front, nutrition;
  try {
    const body = await request.json();
    front = body.front; nutrition = body.nutrition;
    if (typeof front !== "string" || typeof nutrition !== "string" ||
        !front.startsWith("data:image/") || !nutrition.startsWith("data:image/") ||
        front.length + nutrition.length > MAX_BODY) throw new Error("bad body");
  } catch {
    return json({error: "Send both photos and try again."}, 400);
  }
  for (const [label, url] of [["front", front], ["nutrition", nutrition]]) {
    if (url.length < 20000)
      return json({error: "Photo is too small. Move closer and retake.",
                   photo: label, stage: "retake"}, 422);
  }
  const cache = caches.default;
  const cacheKey = new Request("https://claimcheck.cache/" + await sha256(front + nutrition));
  const hit = await cache.match(cacheKey);
  if (hit) {
    const out = await hit.json();
    out.cached = true;
    return json(out);
  }
  const ip = request.headers.get("CF-Connecting-IP") || "unknown";
  const now = Date.now();
  const recent = (sessions.get(ip) || []).filter(t => now - t < 3600_000);
  if (recent.length >= SESSION_LIMIT)
    return json({error: "Live check limit reached for this hour. The cached examples still work.",
                 stage: "limit"}, 429);
  recent.push(now);
  sessions.set(ip, recent);

  const t0 = Date.now();
  const resp = await fetch("https://api.tokenfactory.nebius.com/v1/chat/completions", {
    method: "POST",
    headers: {Authorization: `Bearer ${env.NEBIUS_TOKEN_FACTORY_API_KEY}`,
              "Content-Type": "application/json"},
    body: JSON.stringify({model: MODEL,
      messages: [{role: "system", content: SYSTEM_PROMPT},
        {role: "user", content: [
          {type: "image_url", image_url: {url: front}},
          {type: "image_url", image_url: {url: nutrition}},
          {type: "text", text: "Read the front claim and the nutrition table."}]}],
      response_format: {type: "json_schema",
        json_schema: {name: "claimcheck_read", strict: true, schema: SCHEMA}},
      max_tokens: 8192}),
  });
  const latency = Math.round((Date.now() - t0) / 100) / 10;
  if (!resp.ok)
    return json({error: `Token Factory returned HTTP ${resp.status}. Try again in a moment.`,
                 stage: "model"}, 502);
  const data = await resp.json();
  const usage = data.usage || {};
  const cost = ((usage.prompt_tokens || 0) * PRICE_IN +
                (usage.completion_tokens || 0) * PRICE_OUT) / 1e6;
  let read;
  try { read = JSON.parse(data.choices[0].message.content); }
  catch { read = {readable: false, evidence_quotes: [], claim_text: null}; }
  const decision = decide(read);
  const text = JSON.stringify(decision).toLowerCase();
  if (FORBIDDEN.some(f => text.includes(f)))
    return json({error: "The check could not be completed. Try again.", stage: "model"}, 502);
  const out = {read, decision, model: MODEL, host: "Nebius Token Factory",
               latency_s: latency, cost_usd: Math.round(cost * 10000) / 10000, cached: false};
  await cache.put(cacheKey, new Response(JSON.stringify(out),
    {headers: {"Content-Type": "application/json", "Cache-Control": "max-age=86400"}}));
  return json(out);
}
