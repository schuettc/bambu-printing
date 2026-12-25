# Prepare a plate from a template project

Set up the printer, nozzle, plate, filament and process once in Bambu Studio, then save the project with any model on it as a private template. Studio's command line does not apply presets the way the app does, so new plates copy the template's settings whole instead of loading presets.

## Make a template

In Bambu Studio:

1. Choose the printer and nozzle, the plate type, the filament in each slot and the process at the top of the left panel. Change any setting the prints need.
2. Add any model to the plate (File > Import), so the project saves.
3. Save with File > Save Project As, under a name that says printer, filament, layer and plate. Don't slice first.
4. Close the project. To change a setting later, open it, change it and save over it.

## Prepare a plate

```sh
uv run --locked --project "$S" python "$S/scripts/project.py" prepare template.3mf new-folder part-a.stl part-b.stl
```

`prepare` makes the new folder and writes `plate.3mf`, the template's settings with one object per STL in place of the template's objects. Studio then arranges and slices it into `plate-sliced.3mf`. Each STL must be in millimetres and already oriented: `prepare` keeps the pose and only lets Studio turn parts about Z. The template must be unsliced. Close Bambu Studio's copy of the template before saving over it.

The JSON report lists each part's printed footprint and top height, the time and the grams. It exits non-zero and says do not print when any setting differs from the template (other than the values Studio rewrites on every slice), when an STL is missing or on the plate more than once, when a part extrudes nothing, lies outside the printable area, prints at a different footprint than its turned STL, or stops more than half a layer short of its height. A short top usually means a feature thinner than the line width at the top: thicken it or change the template's walls, and prepare again. `project.py check template.3mf plate-sliced.3mf part-a.stl part-b.stl` runs the checks again on a slice saved from Studio.

Open `plate-sliced.3mf` in Studio and walk through Preview with the operator. Only they send it.
