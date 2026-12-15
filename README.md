# Bambu printing

From your printing project, with Git and [uv](https://docs.astral.sh/uv/) installed:

```sh
git clone https://github.com/schuettc/bambu-printing.git toolkit
mkdir -p .agents/skills
ln -s ../../toolkit/bambu-printing .agents/skills/bambu-printing
S="$PWD/toolkit/bambu-printing"
uv sync --locked --project "$S"
```

For Claude Code use `.claude/skills` in both places instead. Or copy just the inner `bambu-printing` directory (without `.venv`) and set `S` to the copy. Restart the assistant in this project. You can also read [SKILL.md](bambu-printing/SKILL.md) and run the scripts directly. No assistant or machine manager is required. Use Python 3.12–3.14 (uv can provision it); install Bambu Studio for slicing.

Update with `git -C toolkit pull --ff-only`, refresh any copies, check the link with `realpath .agents/skills/bambu-printing`, and repeat the sync. Keep personal models, printer details and outputs outside the checkout. Review changes before sharing. Only the operator sends prints.

## Try it without a printer

From the same project, create a disposable 10 × 20 × 3 mm box in an empty working folder. Run these commands only where `sample.stl` and `views.png` do not already exist:

```sh
uv run --locked --project "$S" python -c 'import trimesh; open("sample.stl", "xb").write(trimesh.creation.box([10, 20, 3]).export(file_type="stl"))'
uv run --locked --project "$S" python "$S/scripts/model.py" inspect sample.stl --units mm --views views.png
```

Expect one watertight component and three orthographic views. See [setup](bambu-printing/references/setup.md) for the A1 and AMS lite, [the skill](bambu-printing/SKILL.md) for pinned read-only status and STL preparation, and [Studio verification](bambu-printing/references/studio.md) for editable projects, support painting and toolpath comparison.

## Compatibility and checks

The project-local link and standalone Python inspection were checked without an assistant. The directory uses the Agent Skills format. Pi and Codex can use the `.agents/skills` layout; Claude Code uses `.claude/skills`. These are installation targets, not claims of live assistant verification. Confirm one discovery inside the project and none outside it after installation or updates.

Run `uv run --locked --project bambu-printing python -m unittest discover -s tests` from the checkout for synthetic checks. They require no printer or Studio connection. For a real job, review the reopened slice with the operator and follow the [lesson workflow](bambu-printing/references/lessons.md) after physical inspection.
