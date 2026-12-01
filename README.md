# Codex Progress

![Codex Progress demo showing five tasks, progress ten minutes ago and now, active agents, and current work](docs/progress-demo.png)

Codex Progress is a desktop companion for Codex and Claude Code sessions
running in your terminal. It shows what the agent is working on, how far
each task has progressed, and when it needs your attention. Finished results
stay visible until you close the window or start new work in that session.

See [INSTALL.md](INSTALL.md) for platform setup, the demo, and troubleshooting.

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

## Development

Run the tests from the repository folder with `python3 -m unittest discover -s tests`
(use `python` on Windows). The native proxy tests run when `wsproto` is installed.
