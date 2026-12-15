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
