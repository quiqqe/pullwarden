# pullwarden command line

Everything the menu does is also a command, so pullwarden works the same without the menu: from a terminal, a script,
cron or CI. This page is the reference. `pullwarden help` prints a short overview, and `pullwarden help COMMAND` gives
the details on one command.

[Русская версия](cli.ru.md)

## Contents

- [Commands](#commands)
- [PR addresses](#pr-addresses)
- [Run options](#run-options)
- [Exit codes](#exit-codes)
- [JSON](#json)
- [Settings](#settings)
- [Files](#files)
- [Scripts and CI](#scripts-and-ci)
- [Compatibility](#compatibility)

## Commands

### Runs

| Command | What it does |
|---|---|
| `pullwarden review PR…` | Reviews exactly these PRs |
| `pullwarden review --all [--repo owner/name]` | Reviews PRs that have no review yet or have a commit newer than the last review |
| `pullwarden fix PR…` | Resolves review threads in the PRs: edits, push without force, replies in the threads. One repository per call |
| `pullwarden auto PR… --rounds N\|--until-ready` | Autonomous mode: review, then fix, then review again, round after round, until the PR is ready to merge or the rounds run out. One repository per call. Without either option it asks in a terminal |
| `pullwarden morning [--weekly]` | Full run: review by selection, tracker, weekly metrics, summary. This is what the schedule runs |
| `pullwarden morning --missed` | Run at login by the schedule: if today's scheduled run was missed, ask whether to run it now |

Every run takes the run lock: one run at a time on the machine. `--dry` publishes and pushes nothing, but **still runs
the model**, so it costs money.

### Status

| Command | What it does |
|---|---|
| `pullwarden prs [--repo owner/name]` | Open PRs of the configured repositories: author, status label, whether the current head is reviewed |
| `pullwarden runs [--limit 20]` | Recent runs, newest first: id, status, report |
| `pullwarden report [ID]` | Opens a report: the latest one, or the run `ID` from `pullwarden runs`. With `--json`, prints that run's JSON result |
| `pullwarden watch` | Follows the current run (Ctrl+C leaves, the run continues) |
| `pullwarden doctor` | Checks git, gh, the engines, clones, plugins and the tracker. Exit code 1 if something is missing |

### Settings

| Command | What it does |
|---|---|
| `pullwarden config init [--lang en\|ru]` | Creates an example config |
| `pullwarden config show` | Shows the config. With `--json`, the full config with defaults |
| `pullwarden config get KEY [--repo owner/name]` | Prints a setting |
| `pullwarden config set KEY VALUE [--repo owner/name]` | Changes a setting |
| `pullwarden config unset KEY [--repo owner/name]` | Removes a setting from the file, so the default applies |
| `pullwarden config options KEY [--repo owner/name]` | The setting's kind, current value and the choices the menu offers |
| `pullwarden repo list` | Configured repositories |
| `pullwarden repo add PATH [--name owner/name]` | Adds a repository by its local clone. The name comes from `origin` unless given |
| `pullwarden repo remove owner/name --yes` | Removes a repository from the config. The clone is never touched |
| `pullwarden plugin list [--repo owner/name]` | Claude Code plugins visible in the clone, and which are used for review |
| `pullwarden plugin install NAME@MARKETPLACE [--scope local\|project\|user]` | Installs a plugin with `claude plugin install` and uses it for review |
| `pullwarden prompt init review_prompt\|review_extra\|fix_extra [--repo owner/name]` | Creates your prompt file from a template and points the setting at it. An existing file is kept |
| `pullwarden prompt review --pr N` · `prompt summary` | Prints a prompt |
| `pullwarden schedule install` · `show` · `remove` | Manages the run in the OS scheduler |

### Menu and help

| Command | What it does |
|---|---|
| `pullwarden` · `pullwarden menu` | The menu |
| `pullwarden help [COMMAND]` | Overview, or the details on one command |

## PR addresses

`review`, `fix` and `auto` take PRs in three forms, several at once, also separated by commas:

| Form | Example |
|---|---|
| Number | `123` or `#123`: a PR of the only configured repository, or of `--repo` |
| Repository and number | `owner/name#123` |
| Link | `https://github.com/owner/name/pull/123` (anything after the number is ignored) |

The repository must be in the config: otherwise the call fails with exit code 2. Names are matched case-insensitively.
Duplicates are dropped. `--prs 1,2` still works and adds to the addresses.

## Run options

`review`, `fix`, `auto` and `morning` take:

| Option | Meaning |
|---|---|
| `--dry` | Write nothing to GitHub. The model still runs |
| `--open` | Open the report when the run ends |
| `--json` | Print one JSON document on stdout (see [JSON](#json)) |
| `--wait [TIME]` | If another run is in progress, wait for it instead of exiting with 5. `90s`, `30m`, `1h`: the unit is required. Without a value, up to 2 hours (the limit of one run). Waiting runs are not queued in order |

`--wait` takes the next word as its value, so put PR addresses before it: `review 12 --wait`, or write `--wait=30m`.
`review --wait 12` fails with 2 instead of taking PR 12 for twelve seconds.

`review` also takes:

| Option | Meaning |
|---|---|
| `--all` | Select PRs as the schedule does: skip drafts, excluded labels, PRs without new commits; at most `max_prs` |
| `--if-new` | With addresses: skip a PR by the same rules as `--all` (draft, excluded label, this head already reviewed), without the `max_prs` limit. For repeated events on the same commit: they are not paid twice |

`auto` also takes:

| Option | Meaning |
|---|---|
| `--rounds N` | At most N review → fix rounds |
| `--until-ready` | Until the PR is ready to merge, at most 10 rounds: every round is paid, and a review can keep finding new things |

Without `--rounds` and `--until-ready`, `auto` asks in a terminal (a number, or Enter for until ready); with `--json` or
without a terminal it fails with 2 instead of waiting for an answer. The menu item runs `auto` and asks the same way.

A round is an ordinary `review` and `fix` of the PRs still in the loop, with their own reports. After a fix with a pushed
commit, the next review checks what changed since the reviewed head. A PR leaves the loop when going on needs a person:

| `outcome` | Why the PR left the loop |
|---|---|
| `ready` | Verdict ✅. pullwarden never merges: a person does |
| `waiting` | Verdict ⏳: it waits for another PR |
| `no_verdict` | The model gave no verdict |
| `review_failed` | The review failed or the engine returned an error |
| `closed` | The PR was closed, merged or is from a fork |
| `stuck` | Fix committed nothing (all replies are "not fixed" or questions, or no open threads): another round would see the same |
| `fix_failed` | Fix did not push: checks failed, push rejected, the branch moved and so on |
| `rounds_exhausted` | The rounds ran out with a ❌ verdict |

`--dry` runs one round: nothing is published, so a second round would see the same PR. The run time limit is 2 hours per
round, not 2 hours for the whole loop.

## Exit codes

| Code | Meaning | Examples |
|---|---|---|
| 0 | Done | Review published, including with the ❌ verdict; nothing to do; PR skipped by `--if-new` |
| 1 | Partly done | One of the PRs failed; a comment was not published; fix checks failed or the push was rejected; `doctor` found a problem |
| 2 | Bad call or environment | Unknown repository, bad address, broken config, bad setting value, missing gh or engine |
| 3 | Run failed | An error outside a single PR; the summary broke off |
| 4 | Timeout | The run took longer than 2 hours (`auto`: 2 hours per round) |
| 5 | Busy | Another run is in progress and `--wait` was not given or ran out |
| 130 | Interrupted | Ctrl+C |

The verdict is not an exit code: ❌ is a successful review, not a failure. To fail a CI job on blockers, read
`result.reviews[].verdict` from the JSON.

## JSON

Every command except `menu`, `help` and `watch` takes `--json`. With it a command prints exactly one JSON document on
stdout and nothing else. Progress goes to stderr. Errors in
the arguments themselves (an unknown option) stay plain text on stderr with exit code 2.

### Envelope

The same for every command:

```json
{
  "schema": 1,
  "command": "review",
  "ok": true,
  "exit_code": 0,
  "run": {"id": "review-2026-12-04-120000", "status": "done", "started_at": "…", "finished_at": "…", "dry": false},
  "result": {},
  "error": null,
  "report": "/…/reports/review-2026-12-04-120000.md"
}
```

| Field | Meaning |
|---|---|
| `schema` | Version of this format. Fields may be added within a version; renaming or removing one means a new `schema` |
| `ok` | Same as `exit_code == 0` |
| `run` | Runs only; `null` for other commands. `status`: `done`, `partial`, `failed`, `timeout`, `interrupted` |
| `result` | The command's data, below. After a failure, what was done before it |
| `error` | `{"code", "message"}` for exit codes 2, 3, 4, 5, 130. Codes: `bad_request`, `bad_config`, `environment`, `busy`, `crash`, `timeout`, `interrupted`. Empty for code 1: the details are in `result` |
| `report` | The Markdown report. PRs, issues and commits in it are links to GitHub, saved diffs and agent streams are `file://` links |

Keys and enumerations are English whatever the config language; `message`, `detail` and report text follow the
config language.

The same document is written next to the report as `reports/<run id>.json`, whatever the outcome: that is the run
history.

### review

```json
"result": {
  "reviews": [{
    "repo": "owner/name", "number": 123, "title": "…", "author": "…", "url": "…", "head": "sha",
    "status": "done",
    "verdict": "block",
    "error": "",
    "findings": [{"level": "blocker", "title": "…", "origin": "…", "body": "…", "path": "src/a.py", "start": 10, "end": 12}],
    "operations": [{"what": "…", "status": "ok", "detail": "url"}],
    "unposted": [],
    "cost_usd": 2.15,
    "subagents": [], "denied": [], "tool_errors": [],
    "raw": "/…/raw stream"
  }],
  "skipped": [{"repo": "owner/name", "number": 7, "reason": "already_reviewed", "detail": "#7 head abc1234 already reviewed"}],
  "report": "/…",
  "cost_usd": 2.15
}
```

| Field | Values |
|---|---|
| `status` | `done`, `failed`, `engine_error` |
| `verdict` | `merge` ✅, `wait` ⏳, `block` ❌, `none` (no verdict found) |
| `findings[].level` | `blocker` 🔴, `non_blocking` 🟡, `suggestion` 🔵, `unknown`. A finding without `path` is a general note |
| `operations[].status` | `ok`, `error`, `skipped`, `rejected` |
| `skipped[].reason` | `draft`, `label`, `already_reviewed`, `no_new_commits`, `limit` |

### fix

```json
"result": {
  "fixes": [{
    "repo": "owner/name", "number": 123, "title": "…",
    "status": "done", "reason": "",
    "commit": "sha", "diff": "/…",
    "threads": [{"id": "…", "label": "…", "decision": "fixed", "text": "…", "path": "…", "line": 10,
                 "published": true, "reply_url": "…", "resolved": true, "note": "", "error": ""}],
    "missing": [], "problems": [],
    "cost_usd": 0.27, "raw": "/…", "error": ""
  }],
  "report": "/…",
  "cost_usd": 0.27
}
```

| Field | Values |
|---|---|
| `status` | `done`, `nothing`, `skipped`, `rejected`, `checks_failed`, `failed`, `interrupted` |
| `reason` | `closed_or_fork`, `busy`, `worktree_left`, `symlinks`, `head_changed`, `pr_closed`, `branch_moved`, `push_rejected` |
| `threads[].decision` | `fixed`, `not_fixed`, `question` |
| `threads[].note` | Why a reply was not published: `dry`, `rejected`, `file_moved`, `checks_failed` |

### auto

```json
"result": {
  "limit": 3,
  "prs": [{"repo": "owner/name", "number": 123, "title": "…", "outcome": "ready", "rounds": 2, "verdict": "merge",
           "commits": ["sha"]}],
  "rounds": [{"number": 1, "review": {…as review…}, "fix": {…as fix…}},
             {"number": 2, "review": {…}, "fix": null}],
  "report": "/…",
  "cost_usd": 4.9
}
```

| Field | Values |
|---|---|
| `limit` | `--rounds`; `0` means `--until-ready` |
| `prs[].outcome` | `ready`, `waiting`, `no_verdict`, `review_failed`, `closed`, `stuck`, `fix_failed`, `rounds_exhausted` (see [Run options](#run-options)); `running` only in a run that was interrupted |
| `prs[].verdict` | Verdict of the last review, as in `review` |
| `prs[].commits` | Commits pushed by the rounds |
| `rounds[].fix` | `null` when no PR of the round needed a fix |

Like a ❌ verdict in `review`, an outcome other than `ready` is not a failure: the exit code is 1 only when a review or fix of
some round failed.

### morning

```json
"result": {"review": {…as review…}, "summary": "…", "summary_error": "", "weekly": false, "summary_cost_usd": 0.4,
           "report": "/…", "cost_usd": 2.55}
```

### Other commands

| Command | `result` |
|---|---|
| `prs` | `{"prs": [{"repo", "number", "title", "author", "draft", "created_at", "updated_at", "head", "labels", "status_label", "reviewed_at", "reviewed_head", "unread", "url"}]}`. The current head is reviewed when `head == reviewed_head`; a non-empty `unread` (files the review did not finish) means reviewed partly, and the next run finishes them |
| `runs` | `{"runs": [{"id", "kind", "status", "started_at", "finished_at", "dry", "exit_code", "report"}]}`. `status` adds `running`; runs from before JSON results have `unknown` and `exit_code: null` |
| `report ID --json` | Prints that run's saved document as it is |
| `doctor` | `{"config": true, "checks": [{"what", "ok", "hint"}]}` |
| `config show` | The full config with defaults. `tracker.token_cmd` keeps only the program, without its arguments |
| `config get` | `{"key", "repo", "value"}` |
| `config set` · `unset` | `{"key", "repo", "value", "notes"}`. `notes`: what to do next, for example reinstall the schedule |
| `config options` | `{"key", "repo", "kind", "value", "options", "free"}`. `free`: any value is accepted, not only `options` |
| `repo list` | `{"repos": [{"name", "path", "engine", "model", "label", "comment"}]}` |
| `repo add` · `remove` | `{"name"}` |
| `plugin list` | `{"plugins": [{"id", "path", "scope", "note", "enabled", "chosen"}]}` |
| `schedule show` | `{"kind", "time", "days", "cron", "files", "commands"}` |
| `schedule install` · `remove` | `{"message"}` |
| `config init` · `prompt init` | `{"path"}`: the file created |
| `plugin install` | `{"id", "scope", "message"}` |
| `prompt review` · `summary` | `{"text"}`: the prompt |
| `morning --missed` | Without a run: `{"missed": "not_due"}` (nothing was missed, or the question was already asked today) or `{"missed": "declined"}`. When the answer is yes, the result of `morning` |

## Settings

Without `--repo` the key is `section.key`: `ui.language`, `schedule.time`, `team.me`, `tracker.project` and so on. With
`--repo owner/name` it is a repository field: `model`, `max_prs`, `skip_labels`. The keys are exactly the fields of the
config; an unknown key fails and lists the known ones. `pullwarden config show --json` shows them all with their values.

Values:

| Kind | How to write it |
|---|---|
| Text | as is: `pullwarden config set --repo o/r model opus` |
| Number | `6`. Where zero makes no sense (`max_prs`), it is refused |
| Yes/no | `true` or `false` (also `yes/no`, `on/off`, `1/0`) |
| Time | `HH:MM`; `9:05` becomes `09:05` |
| List | JSON `'["wip", "hold"]'` or comma separated `wip,hold` |
| Table, list of tables | JSON: `pullwarden config set team.people '[{"github": "a", "name": "Ann"}]'` |
| Choice | one of `pullwarden config options KEY` |

A bad value exits with 2 and leaves the file untouched. Writes change only the value: comments and order in the file stay.
Two commands at once do not lose each other's edit: writes are taken under a lock of the config file.

Changing `schedule.time` or `schedule.days` does not reinstall the OS schedule by itself: run `pullwarden schedule install`.
The command says so when the schedule is installed.

## Files

| What | Where |
|---|---|
| Config | `~/.config/pullwarden/config.toml` (`%APPDATA%\pullwarden` on Windows); `XDG_CONFIG_HOME` moves the folder, `PULLWARDEN_CONFIG` sets the file |
| Reports, run results, raw agent streams | `~/.local/state/pullwarden/reports/` (`%LOCALAPPDATA%\pullwarden` on Windows); `XDG_STATE_HOME` overrides |
| Run lock | `run.lock` next to `reports/` |
| PR list cache | `~/.cache/pullwarden/`; `XDG_CACHE_HOME` overrides |

`PULLWARDEN_NO_NOTIFY=1` turns off OS notifications (servers, tests).

## Scripts and CI

Review a PR and fail the job on blockers:

```bash
pullwarden review "$REPO#$PR" --if-new --wait 1h --json > result.json || exit $?
jq -e 'all(.result.reviews[]; .verdict != "block")' result.json   # fails on the ❌ verdict
```

Pass event values through environment variables, as above, and never paste a PR title or branch into the command line:
they would reach the shell.

A GitHub Actions job on your own runner, where the clone, `gh` and the engine already are:

```yaml
on:
  pull_request:
    types: [opened, synchronize, reopened, ready_for_review]
concurrency:
  group: pullwarden-${{ github.event.pull_request.number }}
  cancel-in-progress: false   # a running review is already paid for and publishing
jobs:
  review:
    runs-on: [self-hosted, pullwarden]
    if: github.event.pull_request.head.repo.full_name == github.repository   # no forks
    steps:
      - run: pullwarden review "$REPO#$PR" --if-new --wait 1h --json > result.json
        env:
          REPO: ${{ github.repository }}
          PR: ${{ github.event.pull_request.number }}
          PULLWARDEN_NO_NOTIFY: "1"
```

The JSON and the reports contain your private code: do not upload them as artifacts of a public repository.

Set up from scratch without the menu:

```bash
pullwarden config init --lang en
pullwarden repo remove owner/repo --yes   # the example repository from init
pullwarden repo add ~/code/app
pullwarden config set team.me my-login
pullwarden config set --repo owner/app max_prs 3
pullwarden doctor
pullwarden review --all --dry
```

## Compatibility

Changes for existing scripts compared with versions before the JSON results:

- A failed run used to exit with 0; now it exits with 3. A bad call used to exit with 1 in places; now it is 2.
- `schedule install` and `remove` during a run exit with 5 instead of 1.
- `config init` over an existing config exits with 2 instead of 1.
- `report` without arguments works as before. `report ID` for a run that does not exist exits with 2 instead of 1.
