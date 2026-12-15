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
