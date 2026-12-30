# Steering AnaxiGraph

One guide for every client. Invoke it as `/anaxi-brief` in Claude Code and Gemini, or
`$anaxi-brief` in Codex. Options are plain text: a window such as `24h`, `steer`, or `ack <id>`.

**Mission:** help AI agents and humans build better software, build it faster, and make every
later change easier, safer and cheaper to deliver. Much shorter CI/CD turnaround is central.
Every briefing says what changed, what we learned and how far the evidence bears on that mission.

- With no option, or a window: write a read-only briefing.
- `steer`: draft a new direction. Only an explicit request from the owner starts this.
- `ack <id>`: a working agent records its own receipt. Nobody does it for another agent.

The maintainer is the owner. Never infer approval or receipt from logs, examples, plans or another agent.

## Where things live

| What | Where |
| --- | --- |
| Live direction, the only one | `docs/steering/CURRENT.md` in the main checkout |
| Earlier directions, never current instructions | `docs/steering/archive/` |
| Mission and research agenda | `docs/roadmap.md` |
| Experiment protocols and findings | `docs/verification-plan.md`, `docs/evidence/`, `experiments/` |
| Shipped behavior and releases | `src/`, `docs/usage.md`, `docs/releases/`, git tags, PyPI |
| Job state | GitHub Actions for `hcekne/anaxigraph-v2`, local processes |

`CURRENT.md` and the archive are ignored by git and never committed, because this repository is
public. They exist only in the main checkout, so do not remove them when cleaning it.
`python3 docs/steering/steer.py where` prints that folder from any linked worktree. A separate
clone or another host does not have it.
Keep status out of the steer. Do not start a parallel research log or a background process.

## Authority and evidence

- Read the live steer before choosing or launching work. It overrides the order of work in the
  roadmap. If there is none, say so; never assemble one from old notes.
- Only the owner can authorize: a release or tag, new spending or paid model trials, skipping
  tests by default, a higher source budget, a change to another project or its CI, or starting,
  pausing or dropping a line of research. Each needs explicit scope. A priority grants no
  permission, and a review date triggers only a review.
- Never change the rules of a running trial. It finishes under its original protocol, or the
  owner stops it and the report records why. Do not quote, analyze or act on partial results,
  including those of stopped trials. For unfinished work use operational metadata only.
- For an urgent stop the owner has authorized, message the working agent at once with the exact
  job, instruction and reason. If you cannot reach it, tell the owner and give the exact text to
  relay. Report the request, its receipt and the verified stop as three separate things.

## Briefing

Start with `python3 docs/steering/steer.py facts 12h` (or the requested window). It writes nothing.
Then read `CURRENT.md`, the roadmap, and the reports that matter. Include unresolved work of any
age. Check that a trial finished before reading its outcome.

Do not edit files, commit, fetch, send messages, acknowledge, or start and stop jobs. Do not run
AnaxiGraph itself: `scan`, `prepare` and similar calls write to its database. An agent's own
messages are claims. Check the ones you rely on against commits, CI or a report, or label them.

Aim for a two-minute read in plain English. Give the time range in UTC and cite a commit, run or
report beside each significant claim.

1. **Bottom line.** Can a developer using AnaxiGraph now do something better or faster? Or did we
   gain only knowledge, regress, or learn too little to say? What needs the owner?
2. **Direction.** The live steer's ID, review trigger, who has acknowledged it, objections, and
   any work that departs from it.
3. **Team.** One row per coding session: task, last verified update, job state, blocker, next
   step. Name stale, duplicated or unattributed work and anything you could not see.
4. **Finished experiments.** Question, baseline, result, sample size, uncertainty and practical
   meaning, including negative results. Check that the comparison is like for like.
5. **Are we in a local optimum?** Answer yes, no or unclear, using these signs:
   - Added lines in `src` against `experiments`, `docs` and `tests`, in the window and since the
     last release. Lines show where effort went. They never show value.
   - User-facing improvements finished, and how long they have waited for a release.
   - Work whose only beneficiary is our own tests, reports or experiment tooling.
   - Evidence by strength: our own repo, replays of public history, a planted fault, a live change
     in another project, a developer other than us. Say how long since the strongest kind.
   - Savings of seconds inside a cycle whose main wait is somewhere else.
6. **Agenda.** Map the work to the steer's ordered priorities. Name neglected ones and the largest
   gap between our evidence and the mission.
7. **Recommendation.** One decision or research question, and what would change your mind. Do not
   act on it.

## Steer

1. Read the latest reports, check running jobs and list the affected agents. Write a complete
   replacement to a scratch file outside the repository. Carry forward every rule that still
   applies, because anything omitted expires. Say what changes, what expires and which decisions
   need approval.
2. Keep it under about 60 lines, in plain English, with these parts in this order:

   ```text
   ---
   id: YYYY-MM-DD-HHMM            (UTC, unique)
   replaces: previous id, or null
   written_by: author and basis
   owner_approved: pending
   review_when: event or date
   ---
   # Current steer
   ## Goal              one or two sentences tied to the mission
   ## Why now           three to five findings, each with its source
   ## Priorities        ordered questions: success test, and what to do if it fails
   ## Stop or avoid     what, why, and whether running jobs finish or stop
   ## Still in force    earlier steer rules to retain
   ## Check in when     events that need the owner
   ## Acknowledgement   last, and empty
   ```

   Every priority names the developer who benefits. At least one tests AnaxiGraph on a real
   change outside this repository, unless the owner decides otherwise.
3. Run `steer.py check DRAFT` and keep the two values it prints. Show the owner the whole draft
   and ask for an explicit yes to that version, spelling out any release, spending, pause or other
   decision it contains. Then wait. Silence is not a yes. Any edit needs a fresh check and yes.
4. After the yes, run `steer.py install DRAFT --expect-current VALUE --approved-draft VALUE
   --approved-at "YYYY-MM-DD HH:MM"`. It takes the shared lock, refuses if the draft or the live
   file changed, archives the old bytes, fills in the approval and swaps the file in one step. If
   it refuses, start again from step 1. Never edit `CURRENT.md` or the archive by hand.
5. Tell each affected agent to read the live steer and acknowledge the ID. Report "written" until
   its entry appears, then "received" for that agent only. Receipt does not prove the work changed.

### Reaching an agent

- **Claude Code:** list the sessions, then send the message to the right one.
- **Codex in tmux:** find its pane with `tmux list-panes -a`, and confirm the session and that its
  input box is empty. Paste the message and press Enter. It arrives during the current turn.
- **`codex queue --thread ID --message TEXT`** waits for the turn to end. Under an active goal that
  can take many hours, so do not rely on it for anything urgent.
- If none of these works, say so and give the owner the exact message to relay.

## Acknowledge

The working agent reads `CURRENT.md`, compares it with its own work, then runs
`steer.py ack ID --agent "client and session" --note "what changes, or no change; any objection"`.
The helper refuses an old ID and replaces only that agent's own line. Use a name that separates
two sessions of the same client.

## Checking this tool

`uv run pytest docs/steering/steer_checks.py` exercises the helper in throwaway repositories. It is
not part of CI. Run it after changing `steer.py`.
