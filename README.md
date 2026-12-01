# Codex Progress

![Codex Progress demo showing five tasks, progress ten minutes ago and now, active agents, and current work](docs/progress-demo.png)

Codex Progress is a desktop companion for Codex and Claude Code sessions
running in your terminal. It shows what the agent is working on, how far
each task has progressed, and when it needs your attention. Finished results
stay visible until you close the window or start new work in that session.

- See [INSTALL.md](INSTALL.md) for platform setup, the demo, and troubleshooting.
- Project generated with an LLM.
- If you find an issue, ask your coding agent to investigate it and open a pull request.

## Features

- Live task tracking for terminal Codex and Claude Code sessions.
- Progress over time, execution time, and active subagent counts.
- Alerts for stalls, blockers, and questions that need your attention.
- Codex check-ins and configurable pause policies for questions and blockers.
- Completion summaries with Git change statistics when available.

## Development

Run the tests from the repository folder with `python3 -m unittest discover -s tests`
(use `python` on Windows). The native proxy tests run when `wsproto` is installed.
