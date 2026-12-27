---
name: code-review
description: Review code or local changes for bugs, regressions, and missing tests.
---

Start with the files or changes the user asked about. For local changes, check
`git status --short`, `git diff`, and `git diff --cached` to see what changed.
Read the surrounding code to verify how each affected path works.

Report the highest-impact findings first. For each finding, identify the
file and function, an input that triggers the problem, and the resulting
behavior. Suggest a focused fix or test.

If you find no concrete problems, say so and mention any behavior you could
not verify. Leave files unchanged unless the user asks for edits.
