import base64, io, sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from server import decide, pixel_gate

def read(p, e, readable=True):
    return {"readable": readable, "protein_per_100g": p, "energy_kcal_per_100g": e,
            "protein_per_serving_g": None, "energy_kcal_per_serving": None}

def test_meets_above_zone():
    assert decide(read(20, 400))["verdict"] == "meets"  # 20%

def test_fails_below_zone():
    assert decide(read(5, 400))["verdict"] == "fails"  # 5%

def test_zone_boundaries_abstain():
    assert decide(read(11, 400))["verdict"] == "abstain"   # 11.0%
    assert decide(read(12, 400))["reason"] == "zone"       # 12.0%
    assert decide(read(13, 400))["verdict"] == "abstain"   # 13.0%

def test_just_outside_zone_answers():
    assert decide(read(10.9, 400))["verdict"] == "fails"
    assert decide(read(13.1, 400))["verdict"] == "meets"

def test_unreadable_and_insufficient_abstain():
    assert decide(read(20, 400, readable=False))["reason"] == "unreadable"
    assert decide(read(None, 400))["reason"] == "insufficient"
    assert decide({})["verdict"] == "abstain"

def test_serving_route():
    r = {"readable": True, "protein_per_100g": None, "energy_kcal_per_100g": None,
         "protein_per_serving_g": 8, "energy_kcal_per_serving": 170}
    d = decide(r)
    assert d["verdict"] == "meets" and d["route"] == "per serving"

def _png(w, h, shade):
    from PIL import Image
    buf = io.BytesIO()
    Image.new("L", (w, h), shade).convert("RGB").save(buf, "PNG")
    return "data:image/png;base64," + base64.b64encode(buf.getvalue()).decode()

def test_pixel_gate_rejects_small_blank_and_garbage():
    assert pixel_gate(_png(100, 100, 200))[0] is False
    assert pixel_gate(_png(800, 800, 200))[0] is False  # blank
    assert pixel_gate("data:image/png;base64,notanimage")[0] is False

def test_pixel_gate_accepts_textured_photo():
    from PIL import Image
    import random
    random.seed(7)
    img = Image.new("L", (800, 800))
    img.putdata([random.choice((30, 220)) for _ in range(800 * 800)])
    buf = io.BytesIO(); img.convert("RGB").save(buf, "PNG")
    url = "data:image/png;base64," + base64.b64encode(buf.getvalue()).decode()
    assert pixel_gate(url)[0] is True
