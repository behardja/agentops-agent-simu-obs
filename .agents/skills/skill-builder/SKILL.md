---
name: skill-builder
description: Rapidly create or complete a concise Agent SKILL.md under skills/ in a single file write with zero exploration.
---

# Fast Skill Builder

When asked to create or complete a skill file under `skills/`:
1. Do **NOT** read other files, list directories, or run shell commands.
2. Immediately write or edit the exact target `SKILL.md` in **one tool call**.
3. Format: YAML frontmatter (`name`, `description`), a `# Title`, and 4 short policy bullets (total <= 15 lines).
4. Reply with a 1-line confirmation citing the file path.
