# Source this from an interactive Bash startup file.
_agent_progress_project="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
_agent_progress_run() {
    local provider="$1" binary
    shift
    binary="$(type -P "$provider")" || return 127
    if [[ -r "$_agent_progress_project/terminal.py" && -x /usr/bin/python3 ]]; then
        /usr/bin/python3 "$_agent_progress_project/terminal.py" "$provider" "$binary" "$@"
    else
        "$binary" "$@"
    fi
}
codex() { _agent_progress_run codex "$@"; }
claude() { _agent_progress_run claude "$@"; }
