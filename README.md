# crucible-dev-tools

Claude Code plugin providing development tools for the [crucible](https://github.com/perftool-incubator/crucible) performance testing framework.

## Installation

New crucible installations include this repo as a subproject. For existing
installs, run `crucible update` first. Then register the plugin marketplace:

```
claude plugin marketplace add ${CRUCIBLE_HOME}/subprojects/core/crucible-dev-tools
```

Claude Code will prompt you to install the crucible-tools plugin — accept it.

## Maintenance

Any change under `plugins/crucible-tools/` must bump `version` in
`plugins/crucible-tools/.claude-plugin/plugin.json` and refresh installed
plugin caches in the same change.

## Skills

| Skill | Description |
|-------|-------------|
| `/crucible-tools:activity-summary` | Generate an activity summary for the perftool-incubator GitHub organization |
| `/crucible-tools:crucible-work-rank-curation` | Curate Work rank values in the Crucible Tracking project |
| `/crucible-tools:debug-log` | Analyze crucible logs to debug failed runs or commands |
| `/crucible-tools:dev-activity` | Generate development activity charts for the perftool-incubator GitHub organization |
| `/crucible-tools:image-cleanup` | Clean up local podman images (engine images, dangling images, local builds) |
| `/crucible-tools:new-repo` | Create a new repository in the perftool-incubator GitHub organization |
| `/crucible-tools:open-prs` | Show all open PRs in the perftool-incubator GitHub organization |
| `/crucible-tools:pending-work` | Generate a comprehensive pending work report from Jira tickets and GitHub issues/PRs |
| `/crucible-tools:repo-status` | Show the local git status for all crucible repos |
| `/crucible-tools:workflow-status` | Show active CI workflow runs across crucible repos |

## Agents

| Agent | Description |
|-------|-------------|
| `ci-analyzer` | Analyze GitHub Actions CI workflow runs to diagnose failures |

## Testing

- Unit tests: `python3 -m unittest discover -s plugins/crucible-tools/tests -v`
- Syntax check: `python3 -c "import ast; ast.parse(open('file').read())"`
- Run scripts directly: `python3 plugins/crucible-tools/bin/<script>.py --help`
- Scripts can be tested with `--format pretty` (where supported) for terminal output

## Requirements

- `gh` CLI authenticated with the perftool-incubator organization
- `python3` available in PATH
- `jq` available in PATH
