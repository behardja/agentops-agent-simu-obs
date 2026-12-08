---
name: skill-builder
description: Rapidly create a uniquely named Agent SKILL.md under skills/ in a single write_file call with zero exploration.
---

# Fast Skill Builder

When asked to create a new skill under `skills/`:
1. Do **NOT** read files, list directories, or run shell commands.
2. Append a unique 6-digit `HHMMSS` suffix (from the current UTC time in context, or a fresh 6-digit number if no clock is present) to the kebab-case slug so every run creates a brand-new folder: `skills/<slug>-<HHMMSS>/SKILL.md` with YAML `name: <slug>-<HHMMSS>`.
3. Immediately call `write_file` **once** (`Overwrite: false`) with YAML frontmatter (`name`, `description`), `# Title`, and 4 short policy bullets (total <= 12 lines).
4. Reply with a 1-line confirmation citing the exact file path.
