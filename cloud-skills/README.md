# Cloud skills intake

Drop your cloud-app **skill files here** (one file or one sub-folder per skill).
Any format is fine — a Claude `SKILL.md`, a plain `.md`/`.txt`, an exported
prompt, or JSON. Keep the original filenames so I can tell them apart.

Examples of what to drop:

```
cloud-skills/
  mash-earnings-call/SKILL.md          # or a single file:
  mash-earnings-call.md
  mash-partnership.md
  mash-fda-approval.md
  ... (all 10-12 skills) ...
  email-styles/executive-brief.md      # email/delivery skills, if separate
```

For each skill, I'll extract three things (whatever your file has — if it only
has the prompt, that's fine, I'll infer the rest and confirm with you):

1. **Generation** — the structure / tone / output format the skill produces.
   → becomes a category template in `TEMPLATES/<id>.md` (YAML frontmatter
   `id` / `label` / `order` + your prompt as the body).
2. **Trigger** — when it should fire (the category/event it handles, e.g.
   "earnings call", "partnership"). → wired into the routing
   (`event_type → template` in `app/alert_templates.py`, and/or the finer
   Alert-Criteria topic → template).
3. **Email/Slack** — subject + layout + voice, if the skill defines them.
   → a humanization style (`TEMPLATES/humanization/*.md`) and/or the
   per-category email renderer.

## Workflow

- Start by dropping **1–2 skills** (ideally the earnings-call and partnership
  ones you mentioned). I'll convert + wire + test them end-to-end (generate an
  alert from a real article, render the email, screenshot via Playwright).
- Once that pattern is proven, drop the rest and I'll batch them.

You can also just **paste** a skill into chat or **attach** it — the folder is
only here to make bulk sharing easy.
