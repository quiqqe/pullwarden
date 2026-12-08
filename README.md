<h1 align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/assets/wordmark-dark.svg">
    <img alt="pullwarden" src="docs/assets/wordmark-light.svg" width="480">
  </picture>
</h1>

<p align="center">
  <img alt="English" src="https://img.shields.io/badge/English-1a7f37?style=for-the-badge">
  <a href="README.ru.md"><img alt="Русский" src="https://img.shields.io/badge/%D0%A0%D1%83%D1%81%D1%81%D0%BA%D0%B8%D0%B9-6e7781?style=for-the-badge"></a>
</p>

<p align="center">Reviews your pull requests, then fixes what it found. From your terminal.</p>

<p align="center">
  <a href="#-installation"><img alt="Python 3.11+" src="https://img.shields.io/badge/python-3.11%2B-3776AB?style=for-the-badge&logo=python&logoColor=white"></a>
  <a href="#-engines"><img alt="Engines: Claude Code, OpenCode, Codex" src="https://img.shields.io/badge/engines-Claude%20Code%20%C2%B7%20OpenCode%20%C2%B7%20Codex-5563F0?style=for-the-badge"></a>
  <a href="#-platforms"><img alt="Platforms" src="https://img.shields.io/badge/macOS%20%C2%B7%20Linux%20%C2%B7%20Windows-24292f?style=for-the-badge"></a>
  <a href="LICENSE"><img alt="License: MIT with Commons Clause" src="https://img.shields.io/badge/license-MIT%20%2B%20Commons%20Clause-8250df?style=for-the-badge"></a>
  <a href="pyproject.toml"><img alt="Runtime dependencies: none on macOS and Linux" src="https://img.shields.io/badge/dependencies-stdlib%20only%2A-2FBF71?style=for-the-badge"></a>
</p>

<p align="center">
  <a href="#-quick-start">Quick start</a> ·
  <a href="#-features">Features</a> ·
  <a href="#-installation">Installation</a> ·
  <a href="#-configuration">Configuration</a> ·
  <a href="#-security-model">Security</a> ·
  <a href="#-faq">FAQ</a>
</p>

---

**pullwarden** is a terminal tool that reviews GitHub pull requests with the coding agent you already use. It leaves comments
on the exact lines, answers review threads, commits fixes, and can do it every day on a schedule. There is no server, no
GitHub App and no account: it runs on your machine with your `gh` login.

> [!WARNING]
> Early software (0.1.0). `review` posts comments and can change labels; `fix` pushes commits to PR branches.
> Start with `--dry`.

## ⚡ Quick start

```bash
pipx install git+https://github.com/quiqqe/pullwarden   # Python 3.11+
cd ~/code/your-repo                                     # a local clone of a GitHub repository
pullwarden                                              # asks for a language, creates the config, opens the menu
```

In the menu choose **Add a repository**: the path, `owner/name` and rule files are detected for you.
Then check the environment and try a review without publishing anything:

```bash
pullwarden doctor
pullwarden review --prs 42 --dry --open
```

<p align="center"><img alt="pullwarden menu in the terminal" src="docs/assets/menu-en.svg" width="760"></p>
<p align="center"><sub>The real menu, rendered from the program's output with a made-up project.</sub></p>

## ✨ Features

| | |
|---|---|
| 🔍 **Line-level review** | Every finding lands on its line. If GitHub refuses the line, it goes to the file; if the file is not in the PR, to a regular comment with a permalink. |
| 🧬 **Finding origin** | Each finding says whether the PR introduced it, it existed before, or it existed and the PR touches it. Three levels: blocker, non-blocking, suggestion. |
| 🛠️ **Fix mode** | Takes unresolved review threads and its own regular PR comments, edits code in a separate worktree, pushes without force, replies as Pullwarden: `✅ fixed`, `🚫 not fixed` with a reason or `❓ needs the author`, and resolves what it fixed. |
| ☀️ **Morning report** | Reviews new PRs across your repositories, checks the issue tracker, adds weekly metrics, and opens one report. |
| 🗓️ **Native schedules** | launchd, systemd timers or cron, Task Scheduler. Nothing of its own stays resident. |
| 🎛️ **A real terminal menu** | Pick PRs with the space bar, change every setting, see labels and people from GitHub. Your comments in the config survive. |
| 🧠 **Bring your own agent** | Claude Code, OpenCode or Codex, per repository, with any model they offer. |
| 📚 **Skills and plugins** | Built-in review skills, your own `SKILL.md`, and Claude Code plugins with a subagent limit. |
| 🌍 **English and Russian** | Asked once on the first start, changeable in the menu. The menu, messages, prompts and PR comments follow it. |
| 🔁 **No noise** | Only new heads are reviewed. Its own open findings are not repeated; resolved but still broken ones are raised again. |

## 🧭 How it works

```mermaid
flowchart LR
    A[Schedule or menu] --> B[pullwarden]
    B -->|PR data, diff, CI logs,<br>rules from the base branch| C[Isolated worktree]
    C --> D[Agent<br>reads files, no commands]
    D -->|text blocks| B
    B -->|checks lines and head| E[GitHub<br>comments, labels]
    B -->|fix mode: checks, commit, push| F[PR branch]
    B --> G[Report on disk]
```

The agent never writes to GitHub. It returns text blocks, and pullwarden decides what can be published:

1. Your clone is only a source of git objects. Work happens in a sibling folder, `<clone>-pullwarden/`, so your branch, files
   and stash stay as they are.
2. Repository rules come from the **base** branch: a PR cannot relax the rules of its own review.
3. If the branch moves during a review, only comments in files that changed since are held back.
4. Anything that could not be posted is saved next to the report; for the summary and diff lines, with a ready-to-run command.

## 📦 Installation

### Requirements

| Tool | Why | Check |
|---|---|---|
| Python 3.11+ | runs pullwarden | `python3 --version` |
| [pipx](https://pipx.pypa.io) | isolated install | `pipx --version` |
| git | worktrees and diffs | `git --version` |
| [GitHub CLI](https://cli.github.com) | all GitHub access | `gh auth status` |
| one [engine](#-engines) | does the reviewing | `claude --version` |

### Step by step

1. **Log in to GitHub** and let git use the same login (fetch and push go over HTTPS):

   ```bash
   gh auth login
   gh auth setup-git
   ```

2. **Install an engine** and log in to it, for example Claude Code:

   ```bash
   npm install -g @anthropic-ai/claude-code
   claude
   ```

3. **Install pullwarden:**

   ```bash
   pipx install git+https://github.com/quiqqe/pullwarden
   ```

4. **Add a repository** in the menu, then run `pullwarden doctor` until every line is `ok`.

5. **Optional: turn on the schedule.** Set the time and days in the menu, then run:

   ```bash
   pullwarden schedule install
   ```

<details>
<summary><b>Update, uninstall, install from source</b></summary>

```bash
pipx reinstall pullwarden            # update
pullwarden schedule remove           # remove the scheduled job first
pipx uninstall pullwarden

git clone https://github.com/quiqqe/pullwarden
pipx install -e ./pullwarden         # edits take effect immediately
```

Uninstalling keeps your config, reports and cache:

| What | macOS, Linux | Windows |
|---|---|---|
| Config | `~/.config/pullwarden/config.toml` | `%APPDATA%\pullwarden\config.toml` |
| Reports | `~/.local/state/pullwarden/reports` | `%LOCALAPPDATA%\pullwarden\reports` |
| Cache | `~/.cache/pullwarden` | `%LOCALAPPDATA%\pullwarden\cache` |

</details>

## 🎮 Usage

| Command | What it does |
|---|---|
| `pullwarden` | Opens the menu |
| `pullwarden review 123 owner/name#45` | Reviews exactly these PRs (a number, `owner/name#N` or a PR link) |
| `pullwarden review --all` | Reviews PRs with a new head since the last review |
| `pullwarden fix 123` | Resolves review threads: edits, push, replies |
| `pullwarden auto 123 --rounds 3` | Review and fix in rounds until ready to merge (`--until-ready`) or N rounds |
| `pullwarden morning` | Full run: review, tracker, weekly metrics, report |
| `pullwarden prs` · `runs` | Open PRs and whether they are reviewed · recent runs |
| `pullwarden watch` · `report [ID]` | Follows the current run · opens a report |
| `pullwarden doctor` | Checks tools, logins, clones, plugins, tracker |
| `pullwarden config set KEY VALUE` · `repo add PATH` | Changes settings without the menu |
| `pullwarden schedule install` · `show` · `remove` | Manages the OS schedule |
| `pullwarden help [COMMAND]` | Overview of all commands, or one in detail |

With several repositories a bare number needs `--repo owner/name`. `--dry` publishes and pushes nothing, but **still runs
the model**, so it costs money.

### For scripts and CI

Everything in the menu is also a command. `--json` prints one JSON document with the result (findings, verdict, what
was published, cost), exit codes tell done from partial, failed, busy or timed out, and `--wait` waits for a running
pass. The full reference, with the JSON format and a GitHub Actions example, is in [docs/cli.md](docs/cli.md).

## 🧩 Engines

| Engine | Review | Fix | Morning report | How access is limited | Tested live |
|---|:---:|:---:|:---:|---|---|
| **Claude Code** | ✅ | ✅ | ✅ | tool allowlist with path rules | permissions and reviews |
| **OpenCode** | ✅ | ✅ | ✅ | deny-by-default permissions | permissions and a review |
| **Codex** | 🧪 | 🧪 | ❌ | Codex's own OS sandbox profile | sandbox only, not with a model |

Tested on macOS. `fix` has been run end to end against a local git remote; with the OpenCode engine it has not been run on
GitHub.

## 🔧 Configuration

Everything is in the menu. The file is plain TOML, and an unknown key is an error:

```toml
[ui]
language = "en"                   # en | ru: menu, messages, prompts and PR comments

[schedule]
time = "12:00"
days = ["mon", "tue", "wed", "thu", "fri"]
weekly_day = "mon"

[team]
me = "octocat"
devs = ["alice", "bob"]
bots = ["dependabot"]

[tracker]
kind = "none"                     # none | youtrack | mcp

[[repo]]
name = "acme/shop"
path = "~/code/shop"
engine = "claude"                 # claude | opencode | codex
model = "opus"                    # empty: the engine's default
label = ""                        # only PRs with this label; empty: all
rules = ["CLAUDE.md", "AGENTS.md"]
comment = true                    # false: report only, nothing is posted
max_prs = 6
skip_drafts = true
skip_labels = []
status_labels = ["In review", "Changes needed", "Ready"]
labels_on_blockers = "Changes needed"
labels_on_merge_ok = "Ready"
```

<details>
<summary><b>Plugins, subagents, skills and your own prompts</b></summary>

| Key | Meaning |
|---|---|
| `plugins` | Claude Code plugins attached to every review, default `pr-review-toolkit`. Missing ones can be installed from the menu. |
| `subagents` | How many subagents the agent may start per PR, default `0`. One more aborts the review. |
| `host` | `true`: use your own Claude Code plugins, skills, hooks and MCP servers (read-only MCP tools). Default `false`: a clean run. Never applies to `fix`. |
| `skills`, `fix_skills` | Built-in names or paths to a folder with `SKILL.md`. The text goes into the prompt, so any engine works. |
| `review_prompt` | A file that replaces the "what to check" section. The output format is always added by pullwarden. |
| `review_extra`, `fix_extra` | Files appended to the prompts. |

</details>

<details>
<summary><b>Checks before a fix is pushed</b></summary>

```toml
[[repo]]
# ...
checks = [
  { glob = "*.php", cmd = ["php", "-n", "-l", "{file}"] },
  { glob = "*.py",  cmd = ["python3", "-m", "py_compile", "{file}"] },
]
```

A check that fails after the edit but passed before blocks the commit. With `count` (a regular expression for an error line)
more errors than before block it too. `pr_checks` are checks of the whole PR (tests, for example) and run once from the
worktree root:

```toml
pr_checks = [{ cmd = ["vendor/bin/phpunit", "--testsuite", "unit"] }]
```

If one fails after the edits, it runs again on the version before them; the commit is blocked only if it passed then. Checks run on your machine with your rights, outside the agent's limits, so use them
only where you trust the PR authors.

</details>

<details>
<summary><b>Issue tracker in the morning report</b></summary>

The tracker is read through an MCP server that your engine already knows. pullwarden takes its definition for the folder of
your clone and allows reading tools only.

```toml
[tracker]
kind = "youtrack"
server = "youtrack"               # name from your engine's MCP settings
project = "PROJ"
stuck_days = 3
statuses = { active = ["In Progress"], in_review = ["Review"] }
```

For Jira or anything else use `kind = "mcp"` with `read_tools` and `prompt_file`.

</details>

## 🔐 Security model

A pull request is untrusted input: its code, text and comments may try to instruct the agent.

| Mode | Agent can read | Agent can write | Commands | Network |
|---|---|---|---|---|
| **review** | the PR worktree | nothing | none¹ | none of its own² |
| **fix** | the PR worktree | the PR worktree, not `.git` | none¹ | none of its own² |
| **morning report** | reports, tracker | nothing | `gh pr list/view`, `gh search`, `gh run list`, `date` | via those commands and the tracker |

<sub>¹ Codex reads files through shell commands inside its sandbox. ² The engine itself talks to its model provider. With
`host = true` reading tools of your MCP servers are also available in review.</sub>

- Project configs of agents from the PR branch (`.opencode`, `.codex`, MCP files) are not applied.
- pullwarden stores no tokens: GitHub access belongs to `gh`, tracker access to your MCP server or a command you choose.
- No force pushes. A fix is not committed if it touches files outside its threads, adds a linter suppression or breaks a check.
- The permission limits have a live test: `python3 tests/live_permissions.py claude` (a small paid run) or `opencode`
  (a free model).

Reports and raw agent streams contain your code. They stay in the reports folder; do not attach them to public issues.
**Found a vulnerability?** Please use [private reporting](https://github.com/quiqqe/pullwarden/security/advisories/new),
not a public issue.

## 💻 Platforms

| | Menu and CLI | Schedule | Status |
|---|---|---|---|
| macOS | ✅ | launchd | developed and tested here |
| Linux | ✅ | systemd timer or cron | generated files are tested, not a live system |
| Windows | `windows-curses` | Task Scheduler | generated commands are tested, not a live system |

GitHub only. GitLab and Bitbucket are not supported.

## ❓ FAQ

<details>
<summary><b>How much does a review cost?</b></summary>

It depends on the model and the size of the PR. In our runs a PR with about 1,000 changed lines cost $0.17 with Haiku and
$1.50 with Opus; a larger real PR cost $3.70 with Opus. Every report shows its cost when the engine reports it. Use
`max_prs`, a smaller model and `skip_labels` to keep it down.
</details>

<details>
<summary><b>How do I change the language?</b></summary>

In the menu under **Interface**, or with `language` in the `[ui]` section. A config without it uses Russian. Earlier
comments in PRs are not translated, and replies of `fix` are recognised in both languages.
</details>

<details>
<summary><b>Does my code leave my machine?</b></summary>

Your engine sends it to its model provider, exactly as when you use that engine by hand. pullwarden itself has no server and
no telemetry. It contacts GitHub, and models.dev for the model list in the menu.
</details>

<details>
<summary><b>Will it touch my working copy?</b></summary>

No. It uses separate worktrees in a sibling folder, its own refs and detached heads, and runs git without your hooks. `fix`
does push to the PR branch, so if you have that branch checked out, pull before your next push.
</details>

<details>
<summary><b>Do subagents make reviews better?</b></summary>

Not in our one comparison: on the same PR, Haiku without subagents left 70 line comments for $0.17, and with three subagents
47 for $0.63. Ten comments from each were checked by hand, and all were correct. That is one run on one model, so try it on
your code.
</details>

<details>
<summary><b>Nothing happened at the scheduled time. Why?</b></summary>

Check that the job is installed (`pullwarden schedule install`; a time in the config alone starts nothing) and that
`pullwarden doctor` is clean. On macOS a run missed during sleep starts on wake. If the Mac was off, at the next login
pullwarden asks once whether to run it now; whatever you answer, it does not ask again that day (and it does not ask if
the run already happened today). Windows asks the same way at logon, systemd catches up on its own, cron does not.
A failed environment check is written only to `~/Library/Logs/pullwarden/review.err`.
</details>

<details>
<summary><b>Why did a comment go to the file or the conversation instead of the line?</b></summary>

GitHub's API refused the line. In our tests it rejected lines outside the diff, and any comment on a file the PR does not
change, although the web page allows more.
</details>

<details>
<summary><b>It reviewed a PR again after I merged main into it.</b></summary>

A new head means a new review, but not from scratch. If the previous review said it read the whole PR, the next one
checks only the changes to the PR files since the previous head, the code that uses what changed, whether the PR code
still fits files that came from main, whatever was left unread last time, and whether earlier findings are fixed. If the
branch history was rewritten (force push), the review is full again.
</details>

<details>
<summary><b>Why does a large PR take several runs?</b></summary>

On a long context the model loses attention and stops reading early. So when diff.patch is longer than `part_lines`
(default 10,000 lines including context and headers, not the PR's +/-), the first review splits it into parts of whole files, and each part is checked by its own run with a
fresh context. Each part sees what the previous ones found and does not repeat it. A final pass checks the links between
parts, CI and the PR description and writes one comment. Parts beyond `max_parts` (default 8) are left for the next
review. `part_lines = 0` turns splitting off.
</details>

<details>
<summary><b>Can I use a local or another provider's model?</b></summary>

Through OpenCode: anything `opencode models` lists is available in the menu.
</details>

<details>
<summary><b>I am moving from another review bot.</b></summary>

Set `marker` to the invisible mark that bot put at the start of its comments. pullwarden recognises one marker at a time.
</details>

## 🚧 Roadmap

- [ ] Skip a review when only the base branch was merged in
- [ ] Report and notification when a scheduled environment check fails
- [ ] Schedule status in the menu
- [ ] Tracker projects, people, statuses and fields as lists in the menu
- [ ] Live verification on Linux and Windows, and of Codex with a model

## 🤝 Contributing

Bug reports and ideas are welcome in [issues](https://github.com/quiqqe/pullwarden/issues). Remove private code and names
from anything you paste.

```bash
git clone https://github.com/quiqqe/pullwarden && cd pullwarden
python3 -m unittest discover -s tests      # free: fake gh and engines, a local git remote
```

The design notes, with the reason behind each safeguard, are in [docs/DESIGN.ru.md](docs/DESIGN.ru.md) (Russian). Rules for changes, including keeping every menu action available as a command, are in [AGENTS.md](AGENTS.md).

## 📄 License

[MIT with the Commons Clause](LICENSE): use it, also at work, change it and share it, but do not sell pullwarden or a paid
service whose value is substantially pullwarden. This makes it source-available rather than open source.
Contributions are accepted under the same terms.

---

<p align="center"><sub>* On Windows the menu needs one package, <code>windows-curses</code>.</sub></p>
