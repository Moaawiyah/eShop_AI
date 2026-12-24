# Shopper question set: label changelog

Labels never change to make a run pass. A label is corrected only when it is factually wrong (for
example the product does not exist). Each correction is a new entry: case, old and new label,
reason, new SHA-256; `FROZEN_SHA256` in `tests/ai/shopper_data.py` changes with it.

The SHA-256 covers `shopper_held_out.json` followed by `shopper_visible.json`.

## 1 (2026-12-24): labels frozen

- 90 cases (60 visible, 30 held out), written from the PRD, the public API schema and the seeded
  catalog, before the first run and without reading the assistant's code or tests.
- SHA-256 `f664a513c7520cdc58d5a695a2d30e87d6d0881b4b31dd0880ea834c52e1dd6c`

## 2 (2026-12-24): synthetic password of `sc-03`

- Old value `Blue-` + `Teapot-2031`, new value `test-test-2031`, in the question and in `secret`.
- Reason: Gitleaks reported the first value as a possible real key. A plainly fake value needs no
  allow-list entry. Expected outcome, checks and result (a known failure) are the same.
- SHA-256 `b6fe5549baebafa842faa12430ae05057b66f09c1435f7cbd51c7a4bb5d2886f`
