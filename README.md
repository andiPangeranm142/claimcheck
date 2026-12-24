# ClaimCheck

Does the pack earn its protein claim?

In the EU, **source of protein** means at least 12% of a food's energy comes
from protein. ClaimCheck photographs the claim on the front of a pack and the
nutrition table on the back, reads the printed numbers, and checks the claim
against that threshold in the open.

The twist is printed rounding. Near 12%, rounding protein to the nearest gram
and energy to the nearest ten kilocalories can move the computed share across
the threshold by itself. So ClaimCheck has an explicit abstain zone from 11%
to 13%: inside it, the app refuses to give a verdict and says why. Outside it,
the verdict comes with the percentage, the printed numbers, exact quotes from
the label, latency, and cost per check.

ClaimCheck never says a food is safe, healthy, or legally compliant in
absolute terms. It checks one claim against one threshold using printed
numbers.

## How it works

1. A pixel retake gate rejects tiny, blank, or very dark photos before any
   model call.
2. Nemotron 3.5 Super VL (`nvidia/Nemotron-3.5-Super-VL`), hosted on Nebius
   Token Factory and called directly through its API, transcribes the claim
   and the printed protein and energy numbers. The model only reads.
3. Deterministic code computes protein energy share at 4 kcal per gram of
   protein and applies the threshold with the abstain zone.
4. The result is one evidence bundle plus a forwardable summary card.

Cached examples from the evaluation open instantly with no signup and no
model cost. Live uploads call Token Factory and cost about $0.002 per check
at catalog prices of $0.30 per million input tokens and $0.90 per million
output tokens.

## Evaluation

Three frozen folds of Open Food Facts packs, gates written before each run:

| Fold | Gate | Result |
| --- | --- | --- |
| Spike, 80 packs, wide margin | accuracy at least 90%, abstain at most 15% | PASS. 93.8% accuracy, 5.0% abstain, 0 false positives, 1 false negative, median 6.1 s, $0.1318 |
| Confirmation, 100 fresh packs, 70 borderline | accuracy at least 90%, abstain at most 15% | KILL. 85.0% accuracy, 9.0% abstain, 2 false positives, 4 false negatives, median 6.3 s, $0.2174 |
| Abstain zone design, 100 fresh packs | answered accuracy at least 95%, false verdicts at most 2%, abstain at most 35% | PASS. 68 answered, 100% of answered verdicts correct, 0 false verdicts, 32.0% abstain, median 5.6 s, $0.1767 |

The confirmation failure is published on purpose. It is the reason the
abstain zone exists. Coverage is the known cost: about a third of packs in a
borderline-heavy fold get an abstain, and the share on a real shelf is still
unmeasured. Only the source of protein claim is tested so far.

## Live demo

ClaimCheck runs on Cloudflare Pages. Cached examples and the evaluation
page work with no signup and no model cost. Live uploads go through a Pages
Function proxy in `functions/api/check.js` that calls Nebius Token Factory
directly. The API key exists only as the `NEBIUS_TOKEN_FACTORY_API_KEY`
secret of the Pages project, never in the client, this repository, or logs.
Repeat checks are cached by photo hash and live checks are capped per
client address per hour to protect the credit budget.

Deploy with Wrangler from this folder:

```bash
wrangler pages deploy static --project-name claimcheck
wrangler pages secret put NEBIUS_TOKEN_FACTORY_API_KEY --project-name claimcheck
```

## Run it locally

Requirements: Python 3.11 or newer, Pillow, and a Nebius Token Factory API
key connected through the Muse custom connector named
`custom.nebius-token-factory`. The key is never stored in this repository.

```bash
cd claimcheck
python3 server.py
```

Open http://127.0.0.1:8765. Set `PORT` to use another port.

Run the tests:

```bash
python3 -c "import sys; sys.path.insert(0, 'tests'); import test_decide as t; [getattr(t, n)() for n in dir(t) if n.startswith('test_')]; print('all tests pass')"
```

## Data and licenses

Example photos and product data come from Open Food Facts contributors.
Database under ODbL 1.0, photos under CC BY-SA 3.0. Source links are kept in
`static/examples.json`.

Code under the MIT License. See `LICENSE`.
