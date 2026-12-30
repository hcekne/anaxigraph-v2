---
name: anaxi-brief
description: Brief the owner on AnaxiGraph progress against its mission, draft a new steer, or acknowledge one. Use for "anaxi-brief", a status or realignment request about AnaxiGraph work, or when told to acknowledge a steer ID.
---

1. Find the root. If the current directory is in a git checkout, take the parent of
   `git rev-parse --path-format=absolute --git-common-dir` and use it if it contains
   `docs/steering/README.md`. Otherwise stop and
   ask the user for the AnaxiGraph V2 checkout.
2. Read `docs/steering/README.md` there afresh, and run its commands from that root.
   If it is missing, say so and take no action.
3. Follow it with the user's arguments, such as `24h`, `steer` or `ack <id>`. With no
   arguments, give the read-only briefing.
