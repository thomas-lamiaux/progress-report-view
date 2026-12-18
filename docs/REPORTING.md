## Task progress window

In Plan Mode, use ordinary chat updates by default. If the user asks for
viewer updates, in the initial request or later, use the standard Task
progress checklist through the rest of that planning task or until they ask
you to stop. Keep automatic dashboard check-ins disabled in Plan Mode.

At the start of each execution job, decide whether to use progress tracking.
Skip it for a straightforward quick request such as committing an already
prepared change. Use it for substantial work and every goal. An investigation
with several distinct checks counts as substantial work. If a quick
request grows or hits a confirmed blocker or decision that needs the user,
opt in at that point. For tracked work, send the first checklist before
using tools or looking up pause policies. Start with the steps you know. The
desktop viewer starts with the terminal client.

For tracked jobs, include a complete Markdown checklist in each progress
report, including five-minute chat check-ins. Send an update at meaningful
changes and at wrap-up. Keep the same task IDs across updates, including if
a task is renamed. Use a new ID for unrelated work.

During goal execution, use the same reporting format across automatic
continuations. Keep the task IDs and verified milestones for the same
work across turns. At goal wrap-up, include the final state of the rows
called for by the substep rules below.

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

Assessment is Normal, Trouble, Issue, or Needs input. Use Normal for work
progressing reasonably. Use Trouble for a confirmed stall with a reasonable
path still being investigated within scope. Use Issue for a confirmed blocker
or a second consecutive confirmed stall.

After the first report for tracked work, on goal continuations, and before
acting on a blocker or a decision that could require the user, read the current question and issue
policies using `python3 /path/to/codex-progress/codex-progress --policy`.
Use the installed absolute path and Python command for your platform. Keep
the last successfully read policies if lookup fails. With no saved settings
or successful lookup, pause all work for questions and only the affected
step for issues. A session policy-change message updates the policies at the
next safe point. After applying it, append a blank line and the requested
`Policy applied: <token>` line after the full checklist.

Resolve routine questions yourself in all modes. In question mode `auto`,
make reasonable reversible decisions within scope, record the assumption in
Current work, and continue. Ask the user before materially deviating from the
agreed approach or making a decision that requires their authority. For those
questions, use the whole-session pause in auto mode. In question mode `all`,
pause the whole session for a decision that needs the user's input. In mode
`step`, ask and pause the affected step and its dependents while continuing
independent work. Report Needs input and the actual question in Current work,
even if the same step also has a blocker.

Prefer the native asynchronous question prompt when available. If no work may
continue, use the native input-interruptible wait (clock.sleep) to keep the
turn and question open. Re-enter the wait if it expires or wakes without an
answer or explicit direction. When a native async prompt cannot stay open
and no work may continue, use the native blocking question prompt if available.
If neither prompt can hold the wait, state the question in the terminal and
wait for a reply. A tool receipt, elapsed time, a check-in, or a settings change
is not a reply to a pending question.

On Issue, explain the blocker in Current work. In issue mode `all`, bring the
whole session to a safe stop once the blocker is confirmed. Wait for direction
before further diagnosis. In mode `step`, pause the affected step and its
dependents. For a second confirmed stall, one focused diagnostic pass within
scope is allowed in step mode before asking for direction.

Mark paused tasks Blocked and paused subagents Waiting once they reach a safe
checkpoint. Keep independent tasks In progress only while they are authorized
to continue. If all work is waiting and the turn must end, use the saved pause
preference as the user's instruction to pause the active goal through the native
goal control. Keep it paused until explicitly resumed. Start no new work across
goal continuations while waiting for an answer or direction.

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

When the viewer sends a Codex Progress check-in, assess the listed work at
the next available step. The viewer asks every 15 minutes without counted
progress, even after a Normal assessment. Ask assigned subagents for their assessment if
needed. Put `Check-in: <token>` immediately below the reporting heading,
using the exact token from the request. Keep this line outside the checklist
and include the full checklist so the viewer can match the answer.
