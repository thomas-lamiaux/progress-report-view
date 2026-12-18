# Codex Progress

![Codex Progress demo showing execution time, model, and weekly budget left above five tasks](docs/progress-demo.png)

Codex Progress is a desktop companion for Codex and Claude Code sessions
running in your terminal. It shows what the agent is working on, how far
each task has progressed, and when it needs your attention. Finished results
stay visible until you close the window or start new work in that session.

- See [INSTALL.md](INSTALL.md) for platform setup, the demo, and troubleshooting.
- Project generated with an LLM.
- If you find an issue, ask your coding agent to investigate it and open a pull request.

## Features

- **Catch up at a glance.** Come back to a running Codex or Claude Code session and see what finished while you were away, which tasks are still moving, and where subagents are helping. In the example above, the config fix is complete while two subagents are investigating a flaky test.

- **See what changed while you worked.** Each task pairs its latest update with its progress estimate from fifteen minutes ago. You can see a fix move from 35% to verified, or read what the agent is investigating when the estimate holds steady. After three minutes, the latest progress column shows how old the update is.

- **See what Codex is running and how much usage is left.** The status row above the tasks shows execution time, model, reasoning effort, and remaining weekly usage. The model label also shows Fast when selected. The budget refreshes every five minutes.

- **Know when to return to the terminal.** If the agent hits a blocker or needs a decision, the viewer brings the affected task to the foreground of the progress window. You can see what needs your attention before switching back to answer.

- **Choose when Codex pauses.** Let independent tasks continue while one step waits for your input, or have the whole session pause. If a task goes 15 minutes without verified progress, the viewer asks Codex for an update. A read-only mode is available if you prefer to just watch.

- **Review the result when you’re ready.** A finished session leaves a summary with execution time and, when available, Git change statistics. It stays on screen until you close it or start another job in that session.

## How it works

1. A [reporting block in `AGENTS.md`](INSTALL.md#set-up-agentsmd) tells Codex when to post a **Task progress** checklist and what each row should contain. Claude Code receives similar instructions through session hooks.
2. The agent writes the checklist in chat. Each task keeps the same ID across updates and carries its status, estimated percentage, last verified milestone, and current work.
3. The Python viewer reads new entries from the local Codex session log or Claude Code transcript and parses the checklist rows.
4. The viewer matches rows by task ID and keeps a timestamped history. The GTK window uses that history to show the latest estimate alongside the estimate from 15 minutes earlier.
5. The weekly budget comes from a separate source. The viewer asks the local Codex daemon for account usage limits every five minutes.

## Development

Run the tests from the repository folder with `python3 -m unittest discover -s tests`
(use `python` on Windows). The native proxy tests run when `wsproto` is installed.
