# Working on pullwarden

Rules for anyone changing this repository, people and coding agents alike. The reasons behind them are in
[docs/DESIGN.ru.md](docs/DESIGN.ru.md).

## The command line is a full interface

pullwarden must work the same without the menu. Every change keeps that true:

- **Every menu action is a command.** A new menu item runs a `pullwarden …` command or calls a function that a command
  calls too. No logic lives only in `menu.py`.
- **Every setting is a command key.** Settings go into the tables in `settings.py`; `config set`, `config options` and the
  menu all read them from there. Config writes go through `settings.edit` (under the config file lock), never straight
  to the file.
- **Every command is documented in three places:** its argparse `help`, a group in `cli.HELP_GROUPS` (`pullwarden help`),
  and [docs/cli.md](docs/cli.md) with [docs/cli.ru.md](docs/cli.ru.md).
- **Every command takes `--json`** (except `menu`, `help` and `watch`, which are for people) and then prints exactly one
  JSON document on stdout, Ctrl+C and errors included. Progress goes to stderr.
- **Exit codes are a contract:** 0 done, 1 partial, 2 bad call or environment, 3 failed, 4 timeout, 5 busy,
  130 interrupted. A new failure maps to one of them.
- **JSON is a contract.** Keys and enumerations are English and never translated. Adding a field is fine; renaming or
  removing one needs a new `results.SCHEMA` and a note in the Compatibility section of docs/cli.md.
- **Run results are data.** `review`, `fix` and `morning` return the dataclasses in `results.py` and fill them as they
  go, so a run that fails halfway still reports what it did.

`tests/test_api.py` and `tests/test_settings.py` check that menu actions, settings and help match the commands. Extend
them with the change instead of weakening them.

## Code

- Python 3.11+, standard library only (plus `windows-curses` on Windows). No new dependencies.
- User-facing text is written in Russian inside `_t(...)` and translated in `catalog_en.py`; `tests/test_i18n.py` finds
  untranslated strings. Technical keys, JSON and logs are not translated.
- The model never publishes, commits or pushes by itself: it returns text blocks, and pullwarden does the writing. Keep
  it that way.
- No names of private projects, companies, colleagues or their PRs in code, tests, docs or commit messages.

## Checks

```bash
python3 -m unittest discover -s tests      # free: fake gh and engines, a local git remote
```

A change is done when the tests pass, the new behaviour has a test that fails without it, and the docs above are
updated. Paid model runs (`tests/live_permissions.py`, real reviews) are not part of the routine check.
