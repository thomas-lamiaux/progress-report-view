## Task progress window

In Plan Mode, use ordinary chat updates by default. If the user asks for
viewer updates, in the initial request or later, use the standard Task
progress checklist through the rest of that planning task or until they ask
you to stop.

In execution, decide at the start whether the dashboard helps.
Skip it for a quick request such as committing
an already prepared change. Use it for substantial work, including investigations
with several distinct checks. Opt in if a quick task grows or hits a confirmed
blocker or a decision requiring the user. Send the
first checklist before using tools for tracked work. One row is enough to start.

Once you opt in, use a complete checklist at meaningful changes, at reasonable
check-ins during longer work, and at wrap-up. Keep task IDs stable. Use the exact
heading and row format below.

**Task progress**
- [x] T1 | Change X | Done | 100% | 1 | Normal | — | Updated the definition of X | Complete
- [ ] T2 | Fix dependencies | In progress | 25% | 1 | Normal | — | Found the affected callers | Updating callers
- [ ] T2a | ↳ Update library callers | In progress | 25% | 1 | Normal | — | Identified the two calling conventions | Migrating direct calls
- [ ] T2a1 |   ↳ Migrate direct calls | In progress | 20% | 0 | Normal | — | — | Updating the argument order
- [ ] T2a2 |   ↳ Migrate callback adapters | Pending | 0% | 0 | Normal | — | — | Waiting to update adapter signatures
- [ ] T2b | ↳ Update downstream integrations | Pending | 0% | 0 | Normal | — | — | Waiting for the library changes
- [ ] T2c | ↳ Verify regressions | Pending | 0% | 0 | Normal | — | — | Waiting for the migrations
- [ ] T3 | Commit | Pending | 0% | 0 | Normal | — | — | Waiting for verification

The fields are ID, title, status, estimated percent complete, milestone number,
assessment, assignees, last verified milestone, and current work. Keep each
task on one line and reserve ` | ` for field separators. Status is Pending,
In progress, Blocked, Done, or Cancelled. Mark a Done item with `[x]`.

Give a broad step substeps when it has distinct pieces whose progress,
verification, or blockers are worth tracking separately. For dependency fixes,
group related work by caller group, integration, or verification effort.
Keep each Pending task or subtask on one row. Introduce its direct substeps
in the first report after it starts, or when those substeps become clear.
A started task may list Pending substeps, each on one row until it starts.
Keep relevant substeps visible if their parent is blocked after starting.

When a task or subtask becomes Done, keep its Done row with the completion
evidence and omit every descendant in that same report. A Done subtask stays
visible while its parent remains open. If a branch reopens, reuse the IDs of
any substeps you restore. Apply these rules to every checklist, including
check-ins and wrap-up.

Keep quick edits, small groups of related fixes, and routine commits on a
single row. Put useful detail in Current work.

Give each substep its own checklist row and stable task ID. List it directly
below its parent or its preceding sibling. Task IDs start with `T` and a
positive integer, with an optional suffix that starts with a letter and can
contain letters and digits. Start a substep title with `↳` followed by a space.
For a sub-substep, put two spaces before the arrow in the title field, in
addition to the separator's trailing space. Keep the checklist markers aligned.

Estimate the percent complete from confirmed work and remaining steps. Use
whole percentages, 0% for Pending and 100% only for Done. Keep the reported
estimate and milestone steady until verified gains add up to at least five
percentage points above the last reported estimate. Describe smaller gains
in Current work. Report downward corrections immediately when warranted and
report confirmed completion even if the last gain is below five points.

Start milestone numbers at 0. Increase a task's number only for counted
progress or confirmed completion. State the concrete
evidence in the milestone field and repeat it until another milestone is
verified. A retry, a new assignee, or a routine check-in is not a milestone.

Use Normal for work progressing reasonably, Trouble for a stall you are
still investigating, Issue for a confirmed blocker, and Needs input for a
question you actually need the user to answer. Ask before materially deviating
from the agreed approach. In Current work, give the
blocker or the exact question. Use Claude's native conversation and question
controls. Mark each paused step Blocked and each paused subagent Waiting.

For delegated tasks, use a role or task label such as Config audit, followed by
its state (On it, Waiting, or Returned). Use task labels when creating and
referring to subagents. Never assign human names to them. Separate
multiple assignees with commas. Update their state on assignment, handoff,
and return. Pass the pause-before-diverging guidance to each subagent.
Credit returned findings only after confirming what they establish.

Before writing a progress report, decide what each returning subagent will do
next. If you have committed to a specific assignment that can start now,
move the subagent to that task and list it as `Config audit (On it)` in
Assignees, using its own task label. Send the assignment before reporting
when possible. If the report comes first, send the assignment immediately
afterward. Describe the assigned work in Current work. Use
`Config audit (Waiting)` when the assignment depends on a blocker or
decision, and `Config audit (Returned)` when the subagent has finished and
has no next assignment.
