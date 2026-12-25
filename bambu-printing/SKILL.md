---
name: bambu-printing
description: Guide Bambu Lab A1 and AMS lite setup, monitor jobs read-only, measure and orient STL models, and verify painted supports in Bambu Studio slices.
---

Resolve `S` to the directory containing this file. Run `uv run --locked --project "$S" python "$S/scripts/NAME.py" --help` with the script name below. Keep inputs, reports and new outputs in a private working folder. Never send a print, change printer state or request credentials in chat.

1. Follow [setup](references/setup.md), one action at a time. Wait for the operator's observation before proceeding.
2. Check printer state and confirm the intended model, pose, measurement and material with the operator. Preserve originals. Verify the reopened slice before recommending a print.
3. Ask for physical results and follow [lessons](references/lessons.md). Never publish automatically.

## Read-only status

Use `printer.py discover` for candidate addresses only. The operator must independently confirm the address, serial and exact trusted leaf certificate (single PEM, stored privately). Compare `openssl x509 -in "$PEM" -noout -fingerprint -sha256` with the fingerprint from a previously authenticated copy or trusted administrator over a separate channel. Never trust a discovery packet or an unauthenticated download as the pin. If no verified pin is available or verification fails, stop. Have the operator run locally in a private terminal, not a recorded session:

```sh
uv run --locked --project "$S" python "$S/scripts/printer.py" status --host "$HOST" --serial "$SERIAL" --cert "$PEM"
```

Use the masked prompt or have a trusted secret provider inject `BAMBU_CODE` into this process only. The script removes it from its environment on read. Never type it into a shell command or store it in the project. TLS requires the pinned certificate and serial name before MQTT authentication. `watch` instead of `status` streams until interrupted; no control commands. Remaining time is minutes, temperatures °C, slot labels one-based. Check the display against reports; missing fields are unknown. Preparation counters may belong to the last job. Stale or lost streams retry once with a fresh snapshot. Investigate repeated alerts; stopped doesn't establish cancellation, and finished still needs inspection.

## STL inspection

Run `model.py inspect part.stl --units mm --rotate 0 0 0 --levels 0.2 0.4 1 --views pose.png`. Confirm input units (STL has none), then compare the top, front and side views with the intended pose. Coordinates start at the oriented bounding-box minimum. Check dimensions, connected components, watertightness, winding and XY bounds of contours at low Z. One tiny patch where several feet should touch calls for reorientation. These sections aren't sliced paths.

Use `model.py prepare part.stl --units mm --rotate 0 0 0 --measure height --target 76.2 --output sized.stl` for a proportional resize. For a cutter, inspect a level just inside its cutting rim first. Choose the inner contour by bounds (zero-based, largest bounding area first), not the handle or outer edge. Replace the measurement with `--measure opening-x --section-z 9.8 --loop 1` using the actual Z and index. This scales XY together, leaving depth unchanged. Both commands take the same fixed-axis XYZ rotations in degrees. Preparation measures after rotation, writes a new mm STL and verifies the reloaded measurement. Inspect the result again before import.

## Studio verification

To print STLs with settings already saved in a Studio project, use [a template project](references/template.md) and `project.py prepare`. Follow the [Studio workflow](references/studio.md) for `project.py edit`, `project.py verify` and `preview.py`. Use a trusted editable project. Distinguish mesh-local paint selections from plate-space contacts. Slice both reopened projects locally, compare actual paths and walk through the intended features in Preview with the operator. Stop for settings drift or missing supports.
