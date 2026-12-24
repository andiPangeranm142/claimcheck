#!/usr/bin/env python3
"""ClaimCheck local server.

Nemotron 3.5 Super VL on Nebius Token Factory reads printed numbers only.
Deterministic code applies the EU source of protein threshold with an
explicit abstain zone. No verdict ever claims a food is safe, healthy, or
legally compliant in absolute terms.
"""
import base64, io, json, os, sys, time
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(Path.home() / "workspace/custom-connectors/custom.nebius-token-factory/bin"))
from token_factory import call as tf_call

MODEL = "nvidia/Nemotron-3.5-Super-VL"
THRESHOLD = 12.0
ZONE_LO, ZONE_HI = 11.0, 13.0
PRICE_IN, PRICE_OUT = 0.30, 0.90  # USD per 1M tokens, Token Factory catalog

SYSTEM_PROMPT = """You read two photos of one packaged food.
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
Never guess. JSON only."""

SCHEMA = {"type": "object", "properties": {
    "claim_text": {"type": ["string", "null"]},
    "protein_per_100g": {"type": ["number", "null"]},
    "energy_kcal_per_100g": {"type": ["number", "null"]},
    "protein_per_serving_g": {"type": ["number", "null"]},
    "energy_kcal_per_serving": {"type": ["number", "null"]},
    "serving_size_g": {"type": ["number", "null"]},
    "evidence_quotes": {"type": "array", "items": {"type": "string"}},
    "readable": {"type": "boolean"}},
    "required": ["claim_text", "protein_per_100g", "energy_kcal_per_100g",
                 "protein_per_serving_g", "energy_kcal_per_serving",
                 "serving_size_g", "evidence_quotes", "readable"],
    "additionalProperties": False}

FORBIDDEN = ("safe to eat", "is healthy", "legally compliant", "guaranteed")


def decide(read):
    """Deterministic EU source of protein decision with abstain zone."""
    if not isinstance(read, dict) or not read.get("readable"):
        return {"verdict": "abstain", "reason": "unreadable", "pct": None, "route": None}
    p, e, route = read.get("protein_per_100g"), read.get("energy_kcal_per_100g"), "per 100 g"
    if p is None or not e:
        p, e, route = read.get("protein_per_serving_g"), read.get("energy_kcal_per_serving"), "per serving"
    if p is None or not e or e <= 0 or p < 0:
        return {"verdict": "abstain", "reason": "insufficient", "pct": None, "route": None}
    pct = 4 * p / e * 100
    if ZONE_LO <= pct <= ZONE_HI:
        return {"verdict": "abstain", "reason": "zone", "pct": round(pct, 2), "route": route,
                "protein_g": p, "energy_kcal": e}
    return {"verdict": "meets" if pct > ZONE_HI else "fails",
            "reason": "outside_zone", "pct": round(pct, 2), "route": route,
            "protein_g": p, "energy_kcal": e}


def pixel_gate(data_url):
    """Retake gate: reject tiny, near blank, or very dark photos before any call."""
    try:
        raw = base64.b64decode(data_url.split(",", 1)[1])
        from PIL import Image, ImageStat
        img = Image.open(io.BytesIO(raw)).convert("L")
        w, h = img.size
        if min(w, h) < 320:
            return False, "Photo is too small. Move closer and retake."
        stat = ImageStat.Stat(img.resize((160, 160)))
        if stat.stddev[0] < 12:
            return False, "Photo looks blank or blurred flat. Retake with the table filling the frame."
        if stat.mean[0] < 35:
            return False, "Photo is too dark. Retake in brighter light."
        return True, None
    except Exception:
        return False, "That file is not a readable image. Choose a JPG or PNG photo."


def check(front_url, nutrition_url):
    for label, url in (("front", front_url), ("nutrition", nutrition_url)):
        ok, why = pixel_gate(url)
        if not ok:
            return 422, {"error": why, "photo": label, "stage": "retake"}
    payload = {"model": MODEL,
        "messages": [{"role": "system", "content": SYSTEM_PROMPT},
                     {"role": "user", "content": [
                         {"type": "image_url", "image_url": {"url": front_url}},
                         {"type": "image_url", "image_url": {"url": nutrition_url}},
                         {"type": "text", "text": "Read the front claim and the nutrition table."}]}],
        "response_format": {"type": "json_schema", "json_schema":
            {"name": "claimcheck_read", "strict": True, "schema": SCHEMA}},
        "max_tokens": 8192}
    t0 = time.time()
    status, resp = tf_call("/chat/completions", payload)
    latency = round(time.time() - t0, 1)
    if status >= 400:
        return 502, {"error": f"Token Factory returned HTTP {status}. Try again in a moment.",
                     "stage": "model"}
    raw = resp["choices"][0]["message"]["content"]
    usage = resp.get("usage") or {}
    cost = (usage.get("prompt_tokens", 0) * PRICE_IN +
            usage.get("completion_tokens", 0) * PRICE_OUT) / 1e6
    try:
        read = json.loads(raw)
    except Exception:
        read = {"readable": False, "evidence_quotes": [], "claim_text": None}
    result = decide(read)
    text = json.dumps(result).lower()
    assert not any(f in text for f in FORBIDDEN)
    return 200, {"read": read, "decision": result, "model": MODEL,
                 "host": "Nebius Token Factory", "latency_s": latency,
                 "cost_usd": round(cost, 4), "cached": False}


class Handler(SimpleHTTPRequestHandler):
    def __init__(self, *a, **kw):
        super().__init__(*a, directory=str(ROOT / "static"), **kw)

    def log_message(self, *a):
        pass

    def do_POST(self):
        if self.path != "/api/check":
            return self.send_json(404, {"error": "Not found."})
        try:
            body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            front, nutrition = body["front"], body["nutrition"]
            assert isinstance(front, str) and front.startswith("data:image/")
            assert isinstance(nutrition, str) and nutrition.startswith("data:image/")
            assert len(front) + len(nutrition) < 14_000_000
        except Exception:
            return self.send_json(400, {"error": "Send both photos and try again."})
        code, out = check(front, nutrition)
        self.send_json(code, out)

    def send_json(self, code, out):
        data = json.dumps(out).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)


if __name__ == "__main__":
    port = int(os.environ.get("PORT", "8765"))
    print(f"ClaimCheck on http://127.0.0.1:{port}")
    ThreadingHTTPServer(("127.0.0.1", port), Handler).serve_forever()
