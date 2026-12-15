# Check a Studio project against its slice

Work in a private folder. Start with a trusted, **editable, unsliced** Bambu Studio project using the correct plate, printer, nozzle, filament and process. To use a new STL, import the checked orientation, choose installed profiles and save a new project first. Keep the baseline. Never execute embedded printer code.

## Edit a copy

Run the scripts with `uv run --locked --project "$S" python "$S/scripts/…"` as in the skill. For example:

```sh
uv run --locked --project "$S" python "$S/scripts/project.py" edit base.3mf revised.3mf \
  --set enable_support=1 --member 3D/Objects/object_1.model \
  --box 2 4 3 12 15 9 -0.2
```

- Replace the example numbers. Use `unzip -l base.3mf` to identify the mesh. Check the target part visually, including any instances sharing its mesh. This editor expects one mesh in the chosen Studio XML member, standard vertex/triangle order and millimetres. A box uses local mesh XYZ from the mesh minimum, **not** plate coordinates. Use the oriented STL inspection for bounds. Check Studio hasn't tilted, mirrored or rescaled the part; bake the intended orientation into the STL first if needed.
- The six limits are minimum XYZ then maximum XYZ. The seventh number is the maximum unit face-normal Z: negative selects downward-facing triangles by centroid. Repeat `--box` for more regions. Only selected faces get support enforcer paint, replacing prior support paint there. Inspect thin and coarse triangles manually. Empty selections fail. The editor checks all non-paint bytes in the mesh.
- Repeat `--set key=value` in Studio's own format. The editor preserves a string or a single-element string list and rejects missing or multi-value settings. Check the chosen support mode honors paint. Existing process keys are retained alongside new keys in `different_settings_to_system`; other profile entries stay in place. Do not change profiles or printer code with this command.

Allowed process keys:

- Supports: `enable_support`, `tree_support_branch_diameter`, `tree_support_wall_count`.
- Raft: `raft_layers`, `raft_contact_distance`, `raft_first_layer_expansion`.
- Speeds and threshold: `initial_layer_speed`, `initial_layer_infill_speed`, `gap_infill_speed`, `small_perimeter_speed`, `small_perimeter_threshold`.

## Reopen before judging

1. Close and independently reopen each project in Bambu Studio **as a project**, not geometry only. Confirm dimensions, pose, plate, nozzle, filament and all overrides. Save separate reopened copies. Run `project.py verify revised.3mf reopened.3mf` and repeat for baseline. This checks for added or removed process overrides, changes to registered values and key profile identifiers, and changes to all 11 supported settings even when Studio’s override list is empty. For painting alone, also run `project.py verify base.3mf revised.3mf --member 3D/Objects/object_1.model`. The optional mesh check ignores support paint but flags even a formatting change: investigate before proceeding.
2. Slice the same plate locally in both reopened projects without moving objects. Use Studio's export to save each plate's G-code privately. For sliced 3MF containers, extract the matching `Metadata/plate_1.gcode` (or appropriate plate number) to separate files. Do not compare stale caches. Never send a job.
3. Choose tight regions under each feature from **plate** coordinates in Preview. Include the interface heights but exclude unrelated raft and nearby supports. Keep the model's XY footprint inside the region. For example:

```sh
uv run --locked --project "$S" python "$S/scripts/preview.py" before.gcode after.gcode \
  --box 90 100 2 110 125 18 --image comparison.png --details layers.json
```

Repeat `--box` for each feature. Both XY panels use the same bounds and Z range and put interfaces on top. The JSON reports per-box candidate interface layers and contact bounds; `missing` lists one-based boxes without matches. The detailed file groups extruded lengths, XY bounds and commanded speed ranges by layer and feature. Check the first bed paths separately from the first model paths; Studio can label the raft as support. Compare both against Preview, including coverage under each first island, total layers, time and grams.

This is an estimate, not a simulator. It reads labelled Studio XY lines and I/J arcs, not arbitrary G-code. It samples paths at up to 0.2 mm intervals and looks for model extrusion above interfaces within `--gap` vertically and `--radius` horizontally (defaults 0.6 and 0.5 mm). Adjust for the layer height, intended gap and line width. Proximity doesn't prove adhesion or sufficient coverage. Stop for missing contacts, settings drift, missing metrics or unexplained discrepancies. Scrub through contact layers in Studio with the operator; only they decide whether to print.
