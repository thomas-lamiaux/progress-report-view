# Codex Progress

Follow local terminal Codex and Claude Code work in a small desktop window.
Each task the agent opts into gets its own table with task progress, execution time, subagent counts, and
anything waiting for your attention. Finished results stay visible until
you close them or start new work in that session.

## Quick start

1. Install and sign in to the [Codex CLI](https://learn.chatgpt.com/docs/cli).
   Run Codex normally with its local daemon. Use the same user account and
   `CODEX_HOME` for Codex and the viewer.
2. Clone the repository.

   ```sh
   git clone https://github.com/thomas-lamiaux/progress-report-view.git codex-progress
   cd codex-progress
   ```

3. Install the dependencies for your OS below and open the demo. The demo
   uses sample data and works before you configure Codex.
4. Add the reporting block below to your `AGENTS.md` and replace the sample
   command with the absolute path to your copy of the launcher. Start a fresh Codex
   session and give it a multi-step task in execution mode.
5. On Ubuntu with Bash, install the terminal integration below. On macOS
   and Windows, the manual Codex viewer remains available.

### Ubuntu

Verified on Ubuntu 26.04 with Codex CLI 0.172.0.

```sh
sudo apt update
sudo apt install python3-gi gir1.2-gtk-4.0 gir1.2-soup-3.0
./codex-progress --demo
```

Add this line to your interactive Bash startup file (usually `~/.bashrc`),
using the absolute path to your checkout:

```sh
source "/path/to/codex-progress/terminal.bash"
```

Open a new Bash terminal and run `codex` or `claude` as usual. Each provider
shares one viewer per profile across its terminal clients. The viewer exits
after the last client closes. Remove the source line to uninstall this
integration. Use the system Python for the GTK bindings.

Claude Code loads the instructions in `CLAUDE-REPORTING.md` through hooks
for the wrapped terminal session. It supports checklist updates and status
banners. Answer questions in the Claude terminal. Automatic check-ins, live
policy changes, and Claude goal-continuation tracking are unavailable in
this integration. Codex retains those features for Codex sessions.


### macOS

**Native verification pending.** Use [Homebrew](https://brew.sh/) and its
Python from a regular terminal, so the interpreter can see Homebrew's GTK
bindings. Start with Apple Silicon.

```sh
brew install pygobject3 gtk4 libsoup
python3 codex-progress --demo
python3 codex-progress --doctor
python3 codex-progress
```

If `--doctor` cannot import `gi`, check that `command -v python3` points to
Homebrew's Python. A virtual environment or the system Python may hide the
installed bindings.

### Windows 11 x64

**Native verification pending.** Install the native Codex CLI and
[MSYS2](https://www.msys2.org/). Launch **MSYS2 UCRT64** and update it with
`pacman -Syu`. Follow any prompt to close the terminal, then reopen UCRT64
and finish the update. Use that same shell for these commands.

```sh
pacman -S --needed mingw-w64-ucrt-x86_64-python mingw-w64-ucrt-x86_64-python-gobject mingw-w64-ucrt-x86_64-gtk4 mingw-w64-ucrt-x86_64-python-wsproto
python codex-progress --demo
python codex-progress --doctor
python codex-progress
```

Run Codex in a non-administrator PowerShell window. Make sure the native
`codex.exe` is also on PATH from UCRT64. The viewer uses Codex's local daemon
proxy, so it does not need a TCP listener, WSL, or remote control enabled.
For daemon startup errors, see
[Codex daemon platform support](https://github.com/openai/codex/blob/main/codex-rs/app-server-daemon/README.md#platform-support).

## Choose how work pauses

Right-click a Codex progress window to set your personal defaults for
questions and issues or change the policy for that session. The manual Codex
viewer also offers a setup dialog on its first launch. **Use defaults** removes the session override. An active
session applies a change at a safe point, and the menu shows **Pending** until
Codex confirms it. A saved change also applies when the session next looks up
its policies. The viewer stores these settings in `progress-settings.json`
in your Codex home folder.

A question that needs your input appears in the terminal. In the Codex TUI,
open the queued question with **Shift+Left**. Codex can use a blocking prompt
if the queued prompt can't stay open while work is paused. A question Codex
resolves on its own does not display a red banner. While a red banner is
showing, it tells you whether other steps are continuing.

## Set up AGENTS.md

Append the block below to the active global `AGENTS.md` in `CODEX_HOME`
(default `~/.codex` on Linux and macOS, `%USERPROFILE%\.codex` on Windows),
or to a project's `AGENTS.md` to enable progress reports for that project
only. Replace the old Task progress window block when upgrading, and keep
other instructions. Fill in the absolute path in the policy command before
starting a fresh Codex session. If you use `AGENTS.override.md`,
append the block to the active override. Start a fresh Codex session to
load the change. See the [Codex instructions guide](https://learn.chatgpt.com/docs/agent-configuration/agents-md).

<details>
<summary>Copy the AGENTS.md reporting block</summary>

<!-- reporting-block:start -->
````markdown
## Task progress window

In Plan Mode, use ordinary chat progress updates. Skip the structured
Task progress checklist and automatic dashboard check-ins.

At the start of each execution job, decide whether to use progress tracking.
Skip it for a straightforward quick request such as committing an already
prepared change. Use it for substantial work and every goal. If a quick
request grows or hits a confirmed blocker or decision that needs the user,
opt in at that point. For tracked work, send the first checklist before
using tools or looking up pause policies. One row is enough to start. The
desktop viewer starts with the terminal client.

For tracked jobs, include a complete Markdown checklist in each progress
report, including five-minute chat check-ins. Send an update at meaningful
changes and at wrap-up. Keep the same task IDs across updates, including if
a task is renamed. Use a new ID for unrelated work.

During goal execution, use the same reporting format across automatic
continuations. Keep the task IDs and verified milestones for the same
work across turns. Include the final state of each task at goal wrap-up.

**Task progress**
- [ ] T1 | Inspect build logs | In progress | 40% | 1 | Normal | Config audit (On it) | Reproduced the failure with the legacy config | Checking the default values
- [ ] T2 | Verify the fix | Pending | 0% | 0 | Normal | — | — | Waiting for the fix

The fields are ID, title, status, estimated percent complete, milestone number,
assessment, assignees, last verified milestone, and current work. Keep each task on one line and
reserve ` | ` for field separators. Status is Pending, In progress,
Blocked, Done, or Cancelled. Mark a Done item with `[x]`.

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

When the viewer sends a Codex Progress check-in, assess the listed work at
the next available step. The viewer asks every 15 minutes without counted
progress, even after a Normal assessment. Ask assigned subagents for their assessment if
needed. Put `Check-in: <token>` immediately below the reporting heading,
using the exact token from the request. Keep this line outside the checklist
and include the full checklist so the viewer can match the answer.
````
<!-- reporting-block:end -->

</details>

## Read the window

- **Task · 12min** shows the job's execution time. The timer excludes recorded
  waits and gaps between goal turns. Older approval waits without timestamps
  may be included. The total freezes when work ends.
- **-10min** shows the last percentage recorded at least ten wall-clock
  minutes ago. Bold shows verified progress. Small verified gains count once
  they reach five percentage points in total. **Agents** counts subagents
  marked **On it**.
- 🟠 marks a stall within scope, ❓ marks a question for you, and ❌ marks a
  blocker or a second confirmed stall. Questions and blockers replace the
  table with a red screen showing the affected task and its current work.
  Questions take priority when several tasks need attention. The table
  returns when the alerts clear. The viewer asks Codex for an assessment
  after 15 minutes without counted progress. Add `--read-only` to turn off
  viewer messages to Codex while keeping live reports.
- Plan Mode stays out of the viewer. A `/goal` window stays open between
  continuation turns. A finished job replaces its table with a green result
  screen with a short report, execution time, and Git stats when available.
  The stats compare the checkout at the start observed by the viewer with
  the checkout at completion. This includes commits and new non-ignored
  files. Concurrent edits in the same checkout can also count. If the viewer
  misses the baseline or Git is unavailable, it displays execution time alone.
  Stopped jobs without an alert keep their table. Switching views preserves
  the window size.
  The result stays visible until you close it or start new work in that session.
- GNOME with XWayland supports automatic pinning without taking keyboard focus.
  With native Wayland, use **Alt+Space → Always on Top**. macOS and Windows use
  normal windows. Use **Ctrl+Q** in a table window to quit the viewer.

## Troubleshooting

- **The demo does not open.** Check the dependencies and the Python
  interpreter with `--doctor`. Run the viewer from a local desktop session.
- **The demo opens but there are no live windows.** Run
  `codex app-server daemon version` and `--doctor` in the viewer's environment.
  Run an actual multi-step task in a fresh execution-mode Codex session.
  A quick task and Plan Mode should have no window. Check the viewer log
  under `$XDG_RUNTIME_DIR/agent-progress` when diagnosing terminal startup.
- **The daemon runs but belongs to another profile.** Compare the Codex home
  printed by `--doctor` with the one used to start Codex. Set the same
  `CODEX_HOME` on both sides. `--sessions PATH` narrows which log directory the
  viewer reads. It does not change the daemon.
- **Check-ins are missing.** Confirm the session is actively executing and
  the viewer was launched without `--read-only`. A controlled test can use
  `--check-after 30` to shorten the wait to 30 seconds.

Run the tests from the repository folder with `python3 -m unittest discover -s tests`
(use `python` on Windows). The native proxy tests run when `wsproto` is installed.
