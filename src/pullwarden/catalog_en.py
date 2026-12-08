"""Английский каталог: русский текст из кода → перевод. Полноту и подстановки сверяет tests/test_i18n.py."""

EN = {
    "конфиг: {}":
        "config: {}",
    "расписание: {} {}":
        "schedule: {} {}",
    "отчёт: {}":
        "report: {}",
    "== {} (Ctrl+C — выйти, прогон продолжится)":
        "== {} (Ctrl+C to leave, the run continues)",
    "создан: {} — впиши свои репозитории":
        "created: {}. Add your repositories",
    "  {}  {}  движок {}{}{}{}":
        "  {}  {}  engine {}{}{}{}",
    "идёт прогон: менять расписание после него, иначе установка его оборвёт (pullwarden watch)":
        "a run is in progress: change the schedule after it, otherwise installing would interrupt it (pullwarden watch)",
    "в конфиге нет [schedule] time":
        "no [schedule] time in the config",
    "планировщик: {}":
        "scheduler: {}",
    "репозитория {} нет в конфиге":
        "repository {} is not in the config",
    "прогонов ещё не было":
        "no runs yet",
    "отчётов ещё нет":
        "no reports yet",
    "укажи --pr N":
        "specify --pr N",
    "PR #{} в {} не найден":
        "PR #{} not found in {}",
    "Ревью PR и решение комментариев силами AI-агентов":
        "AI pull request review and review comment fixes",
    "меню: запуск и настройки стрелками (то же, что pullwarden без аргументов)":
        "menu: run and configure with the arrow keys (same as pullwarden without arguments)",
    "конфиг: init — создать пример, show — показать":
        "config: init creates an example, show prints it",
    "язык: меню, сообщения, промпты и комментарии":
        "language of the menu, messages, prompts and comments",
    "проверить git, gh и движки":
        "check git, gh and the engines",
    "расписание ревью в планировщике ОС":
        "review schedule in the OS scheduler",
    "ревью PR":
        "review PRs",
    "owner/name из конфига; по умолчанию все":
        "owner/name from the config; all by default",
    "номера PR через запятую: ревьюить ровно их":
        "PR numbers, comma separated: review exactly these",
    "отбор по новым коммитам с последнего ревью":
        "PRs with new commits since the last review",
    "ничего не писать в GitHub, только отчёт":
        "write nothing to GitHub, report only",
    "открыть отчёт после прогона":
        "open the report after the run",
    "при входе в систему: если прогон по расписанию сегодня пропущен, один раз спросить, запустить ли его":
        "at login: if today's scheduled run was missed, ask once whether to run it",
    "пропущенный прогон: не сегодня":
        "missed run: not today",
    "Ревью по расписанию в {} было пропущено. Запустить сейчас?":
        "The scheduled review at {} was missed. Run it now?",
    "Не сегодня":
        "Not today",
    "Запустить":
        "Run",
    "решить комментарии ревью в PR: правки, пуш, ответы в треды":
        "resolve review comments in PRs: edits, push, replies in threads",
    "owner/name из конфига; нужен, если репозиториев несколько":
        "owner/name from the config; required with several repositories",
    "номера PR через запятую":
        "PR numbers, comma separated",
    "ничего не коммитить, не пушить и не публиковать":
        "do not commit, push or publish anything",
    "полный прогон: ревью по отбору, YouTrack, недельные метрики, сводка (так идёт по расписанию)":
        "full run: review, tracker, weekly metrics, summary (this is what the schedule runs)",
    "добавить недельные метрики не в weekly_day":
        "add weekly metrics on a day other than weekly_day",
    "ничего не писать в GitHub":
        "write nothing to GitHub",
    "показать промпт: review — для PR, summary — сводки":
        "show a prompt: review for a PR, summary for the summary",
    "уже есть: {}":
        "already exists: {}",
    "нет":
        "none",
    "  нет конфига: {}":
        "  no config: {}",
    "движок {}":
        "engine {}",
    "--prs вместе с --repo: в конфиге несколько репозиториев":
        "--prs needs --repo: there are several repositories in the config",
    "укажи --prs 1,2 (конкретные PR) или --all (отбор по новым коммитам, как по расписанию)":
        "specify --prs 1,2 (particular PRs) or --all (PRs with new commits, as on schedule)",
    "в конфиге несколько репозиториев — укажи --repo":
        "there are several repositories in the config, specify --repo",
    "(здесь будут результаты ревью)":
        "(review results will be here)",
    "ошибка: {}":
        "error: {}",
    "\nпрервано":
        "\ninterrupted",
    "  (без записи в GitHub)":
        "  (GitHub writes off)",
    "смотреть ход последнего прогона":
        "follow the latest run",
    "открыть последний отчёт":
        "open the latest report",
    "  лейбл ":
        "  label ",
    "== прогон завершён":
        "== run finished",
    "== прогона нет (завершён или прерван)":
        "== no run (finished or interrupted)",
    "НЕТ":
        "NO ",
    "{}: неизвестные ключи {}":
        "{}: unknown keys {}",
    "{}: name должен быть owner/name, а не «{}»":
        "{}: name must be owner/name, not \"{}\"",
    "{}: subagents не может быть меньше 0":
        "{}: subagents cannot be less than 0",
    "{}: engine «{}» не поддерживается, есть: {}":
        "{}: engine \"{}\" is not supported, available: {}",
    "конфига нет: {}. Создать пример: pullwarden config init":
        "no config: {}. Create an example: pullwarden config init",
    "{}: нужен хотя бы один [[repo]]":
        "{}: at least one [[repo]] is required",
    "{}: репозиторий указан дважды":
        "{}: a repository is listed twice",
    "{}: [ui] language «{}» — можно {}":
        "{}: [ui] language \"{}\", allowed: {}",
    "{}: [tracker] kind «{}» — можно {}":
        "{}: [tracker] kind \"{}\", allowed: {}",
    "список строк":
        "a list of strings",
    "{}: {} = {!r} — нужен {}":
        "{}: {} = {!r}, expected {}",
    "{}: нужен ключ {}":
        "{}: key {} is required",
    "{}: {}[{}].cmd — нужен непустой список строк, например [\"php\", \"-l\", \"{{file}}\"]":
        "{}: {}[{}].cmd must be a non-empty list of strings, for example [\"php\", \"-l\", \"{{file}}\"]",
    "{}: [{}] неизвестные ключи {}":
        "{}: [{}] unknown keys {}",
    "список таблиц":
        "a list of tables",
    "список":
        "a list",
    "целое число":
        "an integer",
    "строка":
        "a string",
    "таблица":
        "a table",
    " ❓ нужен ответ автора**\n\n{}":
        " ❓ needs the author**\n\n{}",
    "отдельных файлов правил нет":
        "there are no separate rule files",
    " 🚫 не исправлено**\n\n**Причина:** {}":
        " 🚫 not fixed**\n\n**Reason:** {}",
    "▶ {}#{}: тредов в работу {}":
        "▶ {}#{}: threads to handle {}",
    "## Дополнительно от команды\n\n":
        "## From the team\n\n",
    " ✅ исправлено** в {}\n\n{}":
        " ✅ fixed** in {}\n\n{}",
    " ✅ исправлено**\n\n{}":
        " ✅ fixed**\n\n{}",
    "Пропущен: PR закрыт или из форка, пушить некуда.":
        "Skipped: the PR is closed or comes from a fork, there is nowhere to push.",
    "Нерешённых тредов без ответа агента нет.":
        "No unresolved threads without an agent reply.",
    "Пропущен: остался worktree прошлого запуска `{}` (там может быть коммит после отклонённого пуша). Посмотри `git -C {} log -1` и удали: `git -C {} worktree remove --force {}`.":
        "Skipped: a worktree of a previous run is left at `{}` (it may hold a commit whose push was rejected). Look at it with `git -C {} log -1` and remove it: `git -C {} worktree remove --force {}`.",
    "| Тред | Решение | Ответ |":
        "| Thread | Decision | Reply |",
    "\nСтоимость: ${:.2f}. Поток: {}":
        "\nCost: ${:.2f}. Stream: {}",
    "файл не изменён":
        "the file was not changed",
    "правка не в строках треда":
        "the edit is not on the lines of the thread",
    "Агент счёл замечание исправленным, но {} (`{}:{}`), проверь вручную. Пояснение агента: {}":
        "The agent considers this fixed, but {} (`{}:{}`), please check by hand. Agent's note: {}",
    "Пропущен: ветку обновили во время запуска ({} → {}), перезапусти.":
        "Skipped: the branch was updated during the start ({} → {}), run again.",
    "модель изменила файлы, но ни один тред не подтверждён как fixed: правки не коммитятся":
        "the model changed files, but no thread is confirmed as fixed: the edits are not committed",
    "**Правки не запушены, ответы не опубликованы:**":
        "**The edits were not pushed, the replies were not published:**",
    "Диф сохранён: {}.":
        "Diff saved: {}.",
    " (запись выключена)":
        " (writes are off)",
    "| `{}` | модель не дала решения | — |":
        "| `{}` | the model gave no decision | — |",
    "<details><summary>Диф</summary>":
        "<details><summary>Diff</summary>",
    "Агент счёл замечание исправленным, но файл `{}` не изменён, проверь вручную. Пояснение агента: {}":
        "The agent considers this fixed, but the file `{}` was not changed, please check by hand. Agent's note: {}",
    "Пропущен: в ветке симлинки за пределы worktree: ":
        "Skipped: the branch has symlinks pointing outside the worktree: ",
    "**PR закрыт за время работы** ({}): ничего не запушено и не опубликовано. Диф: {}.":
        "**The PR was closed during the work** ({}): nothing was pushed or published. Diff: {}.",
    "Ветку обновили за время работы ({} → {}): правки перенесены на новую версию.":
        "The branch was updated during the work ({} → {}): the edits were moved onto the new version.",
    "**Ветку обновили за время работы** (head {}), и правки на новую версию не переносятся: ничего не запушено и не опубликовано. Диф: {}.":
        "**The branch was updated during the work** (head {}) and the edits cannot be moved onto the new version: nothing was pushed or published. Diff: {}.",
    " (не опубликован: файл изменился за время работы, перезапусти)":
        " (not published: the file changed during the work, run again)",
    "Агент счёл замечание исправленным, но изменённых под него файлов не назвал, проверь вручную. Пояснение агента: {}":
        "The agent considers the comment fixed but named no files changed for it, check manually. The agent's explanation: {}",
    "Pullwarden: правки по комментариям ревью\n\n{}\n\n{}\n":
        "Pullwarden: address review comments\n\n{}\n\n{}\n",
    "**Пуш отклонён**, ответы не опубликованы: {}":
        "**The push was rejected**, the replies were not published: {}",
    "Коммит {} остался в `{}`.":
        "Commit {} is kept in `{}`.",
    "Запушен коммит {} в `{}`.":
        "Pushed commit {} to `{}`.",
    "✓ {}#{}: запушен {}":
        "✓ {}#{}: pushed {}",
    " (не опубликован)":
        " (not published)",
    "Пропущен: этот PR сейчас обрабатывает другой запуск.":
        "Skipped: another run is handling this PR right now.",
    "Не обработан: запуск прерван.":
        "Not handled: the run was interrupted.",
    "# Решение комментариев {}{}\n\nСтоимость: ${:.2f}\n\n":
        "# Review comment fixes {}{}\n\nCost: ${:.2f}\n\n",
    "{}: не найден":
        "{}: not found",
    "{}: ошибок было {}, стало {}":
        "{}: errors before {}, after {}",
    "{}: правка сломала проверку: {}":
        "{}: the edit broke a check: {}",
    " (не опубликован: проверки)":
        " (not published: checks)",
    "Диф до падения сохранён: {}.":
        "The diff before the failure is saved: {}.",
    "**Упал:** {}":
        "**Failed:** {}",
    "{}: ошибок {}":
        "{}: errors {}",
    "изменены файлы вне исправленных тредов: ":
        "files changed outside the fixed threads: ",
    "правка добавляет запрещённое (подавление проверок): ":
        "the edit adds something forbidden (a check suppression): ",
    " [ответ]({})":
        " [reply]({})",
    " (сухой режим)":
        " (dry run)",
    " **ошибка публикации:** {}":
        " **publishing error:** {}",
    "claude plugin install: код {}":
        "claude plugin install: code {}",
    "плагин {} не установлен — меню: «плагины для ревью»":
        "plugin {} is not installed — menu: \"plugins for review\"",
    "установлено":
        "installed",
    "агенты ревью от Anthropic: code-reviewer, silent-failure-hunter, pr-test-analyzer и др.":
        "review agents by Anthropic: code-reviewer, silent-failure-hunter, pr-test-analyzer and others",
    "Дополнение к промпту {}: правила и акценты команды, что игнорировать. Пиши обычным текстом.\n":
        "Addition to the {} prompt: the team's rules and priorities, what to ignore. Write plain text.\n",
    "добавлен {} — ниже его настройки":
        "added {}, its settings are below",
    "{}д":
        "{}d",
    "— по умолчанию":
        "— default",
    "— не задано":
        "— not set",
    "провайдер":
        "provider",
    "модель {}":
        "model {}",
    "новое значение":
        "new value",
    "загружаю плагины…":
        "loading plugins…",
    "плагины для ревью":
        "plugins for review",
    "ревью":
        "review",
    "решения комментариев":
        "comment fixing",
    "файл (нет — создам шаблон; пусто — стандартный)":
        "file (missing: a template is created; empty: standard)",
    "путь к локальному клону":
        "path to the local clone",
    "отменено":
        "cancelled",
    "не git-клон: «{}»":
        "not a git clone: \"{}\"",
    "репозиторий на GitHub (owner/name)":
        "GitHub repository (owner/name)",
    "{} уже есть":
        "{} already exists",
    "репозиторий":
        "repository",
    "— никаких":
        "— none",
    "— стандартный":
        "— standard",
    "задано {} из {}":
        "{} of {} set",
    "{} заполнено":
        "{} filled in",
    "[вкл]":
        "[on]",
    "[выкл]":
        "[off]",
    "{} (Enter — готово, Esc — отмена): ":
        "{} (Enter: done, Esc: cancel): ",
    "Enter — выбрать":
        "Enter: choose",
    "пробел — отметить, Enter — сохранить":
        "space: mark, Enter: save",
    "сначала выбери себя, старшего и разработчиков":
        "choose yourself, the senior and the developers first",
    " {:<20} трекер: {:<20} имя: {}":
        " {:<20} tracker: {:<20} name: {}",
    "— модель по умолчанию":
        "— default model",
    "загружаю варианты…":
        "loading options…",
    "выбор":
        "choice",
    "нет такого пути: {}":
        "no such path: {}",
    "плагины есть только у движка claude; у opencode работают навыки":
        "only the claude engine has plugins; opencode uses skills",
    "{} не установлен — поставить куда (Esc — не ставить)":
        "{} is not installed, where to install it (Esc: do not install)",
    "ставлю {}…":
        "installing {}…",
    "Интерфейс":
        "Interface",
    "Расписание":
        "Schedule",
    "Команда (для сводки и метрик)":
        "Team (for the summary and metrics)",
    "Трекер задач":
        "Issue tracker",
    "Репозитории":
        "Repositories",
    "Добавить репозиторий":
        "Add a repository",
    "репозиториев нет — «Добавить репозиторий» в конце меню":
        "no repositories: use \"Add a repository\" at the end of the menu",
    "\nEnter — вернуться в меню":
        "\nEnter: back to the menu",
    " {}: {}, q/Esc — выйти без изменений":
        " {}: {}, q/Esc: leave without changes",
    " логины в трекере и имена: Enter — изменить, q/Esc — выйти":
        " tracker logins and names: Enter to edit, q/Esc to leave",
    "команда":
        "command",
    "нужно целое больше нуля, а не «{}»":
        "an integer above zero is required, not \"{}\"",
    "нужно целое 0 или больше, а не «{}»":
        "an integer 0 or above is required, not \"{}\"",
    "нужно ЧЧ:ММ, а не «{}»":
        "HH:MM is required, not \"{}\"",
    "{} не установлен — ничего не изменено":
        "{} is not installed, nothing changed",
    "Свой раздел «что проверить»: заменяет стандартный ниже. Формат ответа (блоки комментариев, вердикт)\npullwarden допишет сам — его здесь не нужно.\n\n":
        "Your own \"what to check\" section: it replaces the standard one below. pullwarden adds the answer format (comment blocks,\nverdict) itself, it is not needed here.\n\n",
    "статусы «{}»":
        "statuses \"{}\"",
    "поле «{}»":
        "field \"{}\"",
    " статусы и поля (необязательно): Enter — изменить, q/Esc — сохранить и выйти":
        " statuses and fields (optional): Enter to edit, q/Esc to save and leave",
    "Запуск":
        "Run",
    "Репозиторий {}":
        "Repository {}",
    "удалить этот репозиторий из конфига":
        "remove this repository from the config",
    " pullwarden — ↑↓ выбор, Enter/пробел изменить или запустить, q выход":
        " pullwarden: ↑↓ choose, Enter/space change or run, q quit",
    "; расписание не стоит — «Поставить расписание», когда понадобится":
        "; the schedule is not installed, use \"Install the schedule\" when needed",
    "; идёт прогон — расписание обновится после «Поставить расписание»":
        "; a run is in progress, the schedule will update after \"Install the schedule\"",
    "расписание обновлено":
        "schedule updated",
    " {}: пробел — отметить, a — все, Enter — запустить, q — выход":
        " {}: space: mark, a: all, Enter: run, q: quit",
    " {:3} {:<7} {:<14} {:>4} {:<10} {:<16} {:<14} заголовок":
        " {:3} {:<7} {:<14} {:>4} {:<10} {:<16} {:<14} title",
    " выбрано: {} из {}":
        " selected: {} of {}",
    "загружаю PR…":
        "loading PRs…",
    "— пусто":
        "— empty",
    "не разобрать команду: {}":
        "cannot parse the command: {}",
    "не установлен":
        "not installed",
    "{} не установился: {}":
        "{} was not installed: {}",
    "окно мало":
        "window too small",
    "автор":
        "author",
    "обн.":
        "upd.",
    "СТАТУС":
        "STATUS",
    "лейблы":
        "labels",
    "прогон уже идёт, показываю его ход":
        "a run is already in progress, showing it",
    "значение":
        "value",
    "репозиториев нет":
        "no repositories",
    "не выбран":
        "nothing chosen",
    "не удалось получить PR: {}":
        "could not get PRs: {}",
    "ничего не выбрано":
        "nothing selected",
    "открытых PR нет":
        "no open PRs",
    "логин в трекере":
        "tracker login",
    "имя":
        "name",
    "сохранено: {} → {}":
        "saved: {} → {}",
    "{} убран из конфига (клон не тронут)":
        "{} removed from the config (the clone is untouched)",
    "без изменений":
        "no changes",
    "не удалено":
        "not removed",
    "не сохранено: {}":
        "not saved: {}",
    "да":
        "yes",
    "добавлен":
        "added",
    "удалить {} из конфига? да/нет":
        "remove {} from the config? yes/no",
    "Полный прогон сейчас (ревью, трекер, сводка)":
        "Full run now (review, tracker, summary)",
    "Выбрать PR и проверить":
        "Choose PRs and review",
    "Выбрать PR и решить комментарии":
        "Choose PRs and fix comments",
    "Выбрать PR и решить комментарии (сухой режим)":
        "Choose PRs and fix comments (dry run)",
    "Смотреть ход прогона":
        "Follow the run",
    "Открыть последний отчёт":
        "Open the latest report",
    "Показать промпт сводки":
        "Show the summary prompt",
    "Проверить окружение":
        "Check the environment",
    "Поставить расписание":
        "Install the schedule",
    "Снять расписание":
        "Remove the schedule",
    "в работе":
        "in progress",
    "на ревью":
        "in review",
    "готовы к слитию":
        "ready to merge",
    "готово":
        "done",
    "отменены":
        "cancelled",
    "оценка":
        "estimate",
    "фактическое время":
        "actual time",
    "возвраты с ревью":
        "returns from review",
    "время на ревью":
        "review time",
    "Язык / Language":
        "Язык / Language",
    "Время запуска по расписанию":
        "Scheduled run time",
    "Дни запуска":
        "Run days",
    "День недельных метрик":
        "Weekly metrics day",
    "я (логин GitHub)":
        "me (GitHub login)",
    "старший":
        "senior",
    "разработчики":
        "developers",
    "боты (не считаются в метриках)":
        "bots (not counted in metrics)",
    "логины в трекере и имена":
        "tracker logins and names",
    "трекер задач":
        "issue tracker",
    "сервер трекера (MCP из настроек движка)":
        "tracker server (MCP from the engine settings)",
    "проект":
        "project",
    "задача «застряла» через, дней":
        "an issue is \"stuck\" after, days",
    "статусы и поля задач (необязательно)":
        "issue statuses and fields (optional)",
    "инструменты чтения":
        "reading tools",
    "файл инструкции для трекера":
        "tracker instructions file",
    "локальный клон":
        "local clone",
    "движок":
        "engine",
    "модель":
        "model",
    "брать PR только с лейблом":
        "only PRs with label",
    "лейблы-статусы PR":
        "PR status labels",
    "файлы правил для ревью":
        "rule files for review",
    "писать в GitHub":
        "write to GitHub",
    "пропускать draft":
        "skip drafts",
    "не брать PR с лейблами":
        "skip PRs with labels",
    "лимит PR за прогон":
        "PR limit per run",
    "большой PR, строк":
        "large PR, lines",
    "лейбл при блокерах":
        "label when there are blockers",
    "лейбл, если можно мержить":
        "label when it can be merged",
    "маркер своих комментариев":
        "marker of own comments",
    "как у меня на хосте (плагины, навыки, хуки, MCP)":
        "as on my host (plugins, skills, hooks, MCP)",
    "плагины для ревью (Claude Code)":
        "plugins for review (Claude Code)",
    "субагентов на PR (0 — без них)":
        "subagents per PR (0: none)",
    "навыки ревью":
        "review skills",
    "навыки fix":
        "fix skills",
    "свой раздел «что проверить» (файл)":
        "own \"what to check\" section (file)",
    "дополнение к промпту ревью (файл)":
        "addition to the review prompt (file)",
    "дополнение к промпту fix (файл)":
        "addition to the fix prompt (file)",
    "+ вписать своё…":
        "+ enter your own…",
    "только у меня и только в этом проекте":
        "only for me and only in this project",
    "в репозитории — у всей команды после коммита":
        "in the repository: for the whole team after a commit",
    "у меня во всех проектах":
        "for me in all projects",
    "Ты запущен pullwarden {:%Y-%m-%d} ({:%A}) для руководителя команды. Работай без вопросов, всё решай сам.\nРазрешено только читать: репозиторий, GitHub через gh, трекер задач (если подключён). Ничего не публикуй и не меняй.\nВыведи только итоговый отчёт по шаблону шага «сводка», без промежуточных сообщений: всё, что ты напишешь, попадёт в отчёт.\n\n# Конфиг pullwarden\n```toml\n{}\n```\n\n# Результаты ревью (уже опубликованы pullwarden)\n{}\n":
        "You were started by pullwarden on {:%Y-%m-%d} ({:%A}) for a team lead. Work without questions, decide everything yourself.\nYou may only read: the repository, GitHub through gh, the issue tracker (if connected). Do not publish or change anything.\nOutput only the final report following the template of the \"summary\" step, with no intermediate messages: everything you write goes into the report. Write in English.\n\n# pullwarden config\n```toml\n{}\n```\n\n# Review results (already published by pullwarden)\n{}\n",
    "полный прогон: {} репозиториев, недельные метрики: {}":
        "full run: {} repositories, weekly metrics: {}",
    "трекер не используется":
        "the tracker is not used",
    "нет [tracker] token_cmd — откуда брать токен":
        "no [tracker] token_cmd: where to take the token from",
    "токен трекера не получен: {}":
        "tracker token not received: {}",
    "Трекер задач в этом прогоне недоступен: {}. Шаг трекера не выполняй, секции про задачи не выводи, в «Проблемах прогона» так и напиши.":
        "The issue tracker is not available in this run: {}. Skip the tracker step, do not output the issue sections, and say exactly this in \"Run problems\".",
    "трекер: ":
        "tracker: ",
    "MCP-сервера «{}» нет в настройках {} для {}":
        "MCP server \"{}\" is not in the {} settings for {}",
    "сводка: движок {}":
        "summary: engine {}",
    "движок вернул ошибку: {}":
        "the engine returned an error: {}",
    "# ПРОГОН СВОДКИ УПАЛ\n\n{}. Что вывела модель:\n\n{}\n\nРевью при этом выполнено, его журнал ниже.":
        "# SUMMARY RUN FAILED\n\n{}. What the model output:\n\n{}\n\nThe review is done, its log is below.",
    "сводка упала: {}":
        "the summary failed: {}",
    "токен получен":
        "token received",
    "сводка без заголовка — модель оборвалась, не выведя отчёт":
        "a summary without a heading: the model stopped before the report",
    "\n\nОтказы в правах при сводке: ":
        "\n\nPermission denials in the summary: ",
    "# ПРОГОН СВОДКИ УПАЛ\n\n{}\n\nРевью при этом выполнено, его журнал ниже.":
        "# SUMMARY RUN FAILED\n\n{}\n\nThe review is done, its log is below.",
    "{}\n\n## 7. Журнал ревью\n\nСводка: ${:.2f}. Полный отчёт ревью: {}\n\n":
        "{}\n\n## 7. Review log\n\nSummary: ${:.2f}. Full review report: {}\n\n",
    "(пусто)":
        "(empty)",
    "сводка: {}":
        "summary: {}",
    "пустой вывод":
        "empty output",
    "нет `{}`: {}":
        "no `{}`: {}",
    "gh: вход в GitHub":
        "gh: GitHub login",
    "gh не авторизован: `gh auth login`":
        "gh is not authorized: `gh auth login`",
    "{}: клон {}":
        "{}: clone {}",
    "нет каталога — поправь path в конфиге":
        "no such folder, fix path in the config",
    "{}: движок {}":
        "{}: engine {}",
    "трекер: MCP-сервер":
        "tracker: MCP server",
    "выбери сервер трекера в меню (Трекер → сервер)":
        "choose the tracker server in the menu (Issue tracker → server)",
    "{}: git-репозиторий":
        "{}: git repository",
    "path — не git-репозиторий":
        "path is not a git repository",
    "{}: remote на GitHub":
        "{}: remote on GitHub",
    "{}: git по HTTPS к GitHub":
        "{}: git over HTTPS to GitHub",
    "{}: проверка {}":
        "{}: check {}",
    "нет `{}` из [[repo]] checks — без неё fix не запушит правки":
        "no `{}` from [[repo]] checks, fix will not push edits without it",
    "трекер: не используется":
        "tracker: not used",
    "трекер: MCP-сервер {}":
        "tracker: MCP server {}",
    "нет в настройках {} для этого проекта — меню → Трекер → сервер":
        "not in the {} settings for this project: menu → Issue tracker → server",
    "трекер: read_tools и prompt_file":
        "tracker: read_tools and prompt_file",
    "для kind = mcp нужны read_tools (только чтение) и prompt_file (что проверять)":
        "kind = mcp needs read_tools (read only) and prompt_file (what to check)",
    "трекер: команда токена {}":
        "tracker: token command {}",
    "нет `{}` из [tracker] token_cmd":
        "no `{}` from [tracker] token_cmd",
    "трекер: token_cmd":
        "tracker: token_cmd",
    "трекер: инструкция {}":
        "tracker: instructions {}",
    "нет файла prompt_file":
        "no prompt_file file",
    "не хватает окружения:\n":
        "the environment is incomplete:\n",
    "установи и добавь в PATH":
        "install it and add it to PATH",
    ": сейчас поддерживается только GitHub":
        ": only GitHub is supported now",
    "{}: навык {}":
        "{}: skill {}",
    ": `gh auth setup-git` (fetch и push идут по HTTPS)":
        ": `gh auth setup-git` (fetch and push go over HTTPS)",
    "{}: файл промпта {}":
        "{}: prompt file {}",
    "нет файла":
        "no such file",
    "сводка: движок codex":
        "summary: engine codex",
    "сводку пишет движок первого репозитория, а codex её не умеет (gh в его песочнице не ограничить чтением) — поставь первым репозиторий с claude или opencode":
        "the summary is written by the engine of the first repository, and codex cannot do it (gh cannot be limited to reading in its sandbox): put a repository with claude or opencode first",
    "в клоне нет remote на github.com/":
        "the clone has no remote on github.com/",
    "git не достаёт https://github.com/":
        "git cannot reach https://github.com/",
    "движка":
        "the engine",
    "https://cli.github.com, затем `gh auth login`":
        "https://cli.github.com, then `gh auth login`",
    "https://developers.openai.com/codex (npm i -g @openai/codex), затем `codex login`":
        "https://developers.openai.com/codex (npm i -g @openai/codex), then `codex login`",
    "Node.js (https://nodejs.org): MCP-сервер трекера запускается через npx mcp-remote":
        "Node.js (https://nodejs.org): the tracker's MCP server runs through npx mcp-remote",
    "{}\n**🛡️ Pullwarden** · комментариев к строкам: {}. Вердикт — в общем комментарии.":
        "{}\n**🛡️ Pullwarden** · line comments: {}. The verdict is in the general comment.",
    "ОШИБКА":
        "ERROR",
    "блок {}":
        "block {}",
    "без парного маркера или с неверным заголовком, не опубликован":
        "no matching marker or a wrong header, not published",
    "строки #{} ({})":
        "lines #{} ({})",
    "ПРОПУЩЕН":
        "SKIPPED",
    "запись в GitHub выключена":
        "GitHub writes are off",
    "общий комментарий не опубликован":
        "the general comment was not published",
    "head сменился за прогон ({} → {}), эти файлы с тех пор изменились или историю ветки переписали":
        "head changed during the run ({} → {}): these files changed since or the branch history was rewritten",
    "комментарий":
        "comment",
    "замечание #{}: {}":
        "note #{}: {}",
    "замечание #{}":
        "note #{}",
    "лейбл #{} «{}»":
        "label #{} \"{}\"",
    "ОТКЛОНЕНО":
        "REJECTED",
    "не из labels_on_blockers/labels_on_merge_ok":
        "not one of labels_on_blockers/labels_on_merge_ok",
    "комментарий в чужой PR #{}":
        "comment to another PR #{}",
    "ревью шло по #{}":
        "the review was for #{}",
    "комментарий #{}":
        "comment #{}",
    "строки #{}":
        "lines #{}",
    "не прочитал диф или head: {}":
        "could not read the diff or head: {}",
    "{}; шлю по одному":
        "{}; sending one by one",
    "файл":
        "file",
    "лейбл #{} +«{}»":
        "label #{} +\"{}\"",
    "{}; review мог создаться — проверь PR, по одному не шлём":
        "{}; the review may have been created, check the PR, not sending one by one",
    "## Субагенты\n\nЗапусти субагентов (инструмент Agent), не больше {}: {}. Каждый — независимая проверка одной стороны PR, которая в нём есть (ошибки и их обработка, тесты, правила репозитория, типы, комментарии — выбери самые важные для этого дифа). Каждому передай номер PR, PRSHA, что читать в `.pullwarden-pr/` и его сторону; пусть вернёт находки с файлом и строкой в версии ветки. Находки сведи сам: дубли и ложные убери, итог — в формате ниже. Не запускать можно, только если PR — одни тесты, документация или конфиги; тогда в отчёте напиши почему. {}-й запуск субагента прерывает ревью целиком.\n":
        "## Subagents\n\nStart subagents (the Agent tool), at most {}: {}. Each is an independent check of one side of the PR that is present in it (bugs and error handling, tests, repository rules, types, comments: choose the most important for this diff). Give each the PR number, PRSHA, what to read in `.pullwarden-pr/` and its side; ask for findings with file and line in the branch version. Merge the findings yourself: remove duplicates and false ones, output in the format below. You may skip them only if the PR is just tests, documentation or configs; then say why in the report. Starting subagent number {} aborts the whole review.\n",
    "агенты ревью из подключённых плагинов: {}":
        "review agents from the connected plugins: {}",
    "субагент общего назначения с одной стороной проверки из навыков выше":
        "a general-purpose subagent with one side of the check from the skills above",
    "файлов правил не указано — опирайся на общепринятые практики":
        "no rule files are set, rely on common practice",
    "Лейблы в этом репозитории не задаются — блоки LABEL не выводи.":
        "Labels are not used in this repository: do not output LABEL blocks.",
    "\nPR большой ({} строк): diff.patch и длинные файлы читай частями (offset и limit), но до конца — ничего не пропускай. Что не успел прочитать, перечисли в COVERAGE путями файлов PR, а не строками diff.patch.\n":
        "\nThe PR is large ({} lines): read diff.patch and long files in parts (offset and limit), but to the end, skipping nothing. List whatever you did not manage to read in COVERAGE as PR file paths, not diff.patch lines.\n",
    "\n## Повторное ревью\n\nЭтот PR уже проверялся на PRSHA `{}`, его находки — в comments.json. Весь PR заново не перепроверяй, проверь:\n1. `.pullwarden-pr/delta.patch` — изменения файлов PR с `{}` до PRSHA — целиком, вместе с вызывающими, наследниками и реализациями изменённых функций, методов, классов и констант.\n2. `.pullwarden-pr/upstream.txt` — файлы вне PR, изменённые с `{}` (в ветку влили базу). Код PR, который на них опирается (наследует, вызывает, реализует, переопределяет), проверь на совместимость с их новой версией.\n3. `.pullwarden-pr/unread.txt` — что прошлое ревью не дочитало: прочитай и проверь, как в первый раз.\n4. Открытые находки с `{}` в comments.json — исправлены ли; исправленные не повторяй.\ndiff.patch и base/ — для справки. Если всё же заметишь ошибку в остальном коде PR, к пометке происхождения добавь «пропущено в прошлом ревью».\n":
        "\n## Repeat review\n\nThis PR was already reviewed at PRSHA `{}`; its findings are in comments.json. Do not re-check the whole PR, check:\n1. `.pullwarden-pr/delta.patch`: changes to the PR files from `{}` to PRSHA, in full, together with the callers, subclasses and implementations of the changed functions, methods, classes and constants.\n2. `.pullwarden-pr/upstream.txt`: files outside the PR changed since `{}` (the base was merged into the branch). Check that PR code relying on them (extending, calling, implementing, overriding) is compatible with their new version.\n3. `.pullwarden-pr/unread.txt`: what the previous review did not finish reading: read it and check it as on a first review.\n4. Open findings starting with `{}` in comments.json: whether they are fixed; do not repeat fixed ones.\ndiff.patch and base/ are for reference. If you still notice an error in the rest of the PR code, add \"missed in the previous review\" to its origin mark.\n",
    "▶ ревью {}#{}":
        "▶ review {}#{}",
    "| Операция | Статус | Результат |":
        "| Operation | Status | Result |",
    "**Слей:** {}":
        "**Merge:** {}",
    "#{} в очереди (лимит {})":
        "#{} queued (limit {})",
    "; иначе строку LABEL не выводи.":
        "; otherwise do not output a LABEL line.",
    "упавших проверок с логами нет\n":
        "no failed checks with logs\n",
    "конфликтов нет\n":
        "no conflicts\n",
    "Общий комментарий не опубликован, отправить: `gh pr comment {} --repo {} --body-file {}`":
        "The general comment was not published, to send it: `gh pr comment {} --repo {} --body-file {}`",
    "PR не отмечен проверенным: следующий прогон проверит его заново. Отправил вручную — следующий прогон увидит свой комментарий и старые находки не повторит.":
        "The PR is not marked as reviewed: the next run will review it again. If you send it by hand, the next run will see the comment and will not repeat its findings.",
    "Комментарии на строках не опубликованы ({}), проверь PR и отправь: `gh api -X POST repos/{}/pulls/{}/reviews --input {}`":
        "Line comments were not published ({}), check the PR and send them: `gh api -X POST repos/{}/pulls/{}/reviews --input {}`",
    "◀ {}#{} готово, ${:.2f}":
        "◀ {}#{} done, ${:.2f}",
    "_Не подключено: {}_":
        "_Not connected: {}_",
    "| — | — | записей не было |":
        "| — | — | nothing was written |",
    "<details><summary>Не опубликовано: {}</summary>":
        "<details><summary>Not published: {}</summary>",
    "**Ждут:** {}":
        "**Waiting:** {}",
    "**Доработки:** {}":
        "**Changes needed:** {}",
    "**Без вердикта (упало или модель не вывела):** {}":
        "**No verdict (failed or the model did not output one):** {}",
    "{}: в ревью {}, пропущено {}":
        "{}: to review {}, skipped {}",
    "### Дополнительно от команды\n\n":
        "### From the team\n\n",
    "Лейбл-статус: ":
        "Status label: ",
    "изменения с {}":
        "changes since {}",
    "нет\n":
        "none\n",
    "Не дочитано ({}), следующий прогон дочитает: ":
        "Not read to the end ({}), the next run will finish it: ",
    "Не дочитано ({}), и повторное ревью не дочитало ничего из прошлого списка — сам этот head больше не берётся. Проверь эти файлы сам или разбей PR; повторить: `pullwarden review {}`. Файлы: ":
        "Not read to the end ({}), and the repeat review read nothing from the earlier list, so runs no longer take this head by themselves. Check these files yourself or split the PR; to retry: `pullwarden review {}`. Files: ",
    "#{} head {} проверен не полностью: повтор ничего не дочитал":
        "#{} head {} reviewed partly: the repeat read nothing more",
    "\nPR большой ({} строк): delta.patch, файлы из unread.txt и длинные файлы читай частями (offset и limit), но до конца. Что не успел прочитать, перечисли в COVERAGE путями файлов PR, а не строками патча.\n":
        "\nThe PR is large ({} lines): read delta.patch, the files in unread.txt and long files in parts (offset and limit), but to the end. List whatever you did not manage to read in COVERAGE as PR file paths, not patch lines.\n",
    "полностью":
        "in full",
    ", вопросы к {}":
        ", questions to {}",
    "КОНФЛИКТЫ с базой:\n":
        "CONFLICTS with the base:\n",
    ", субагентов {}":
        ", subagents {}",
    "Субагенты ({} из {}): ":
        "Subagents ({} of {}): ",
    "Ошибки инструментов (ревью могло опираться на неполные данные):":
        "Tool errors (the review may rely on incomplete data):",
    "Отказы в правах (если ревью чего-то не хватило — смотри здесь):":
        "Permission denials (if the review lacked something, look here):",
    "**Проверено {} PR: ✅ готово {}, ⏳ ждут {}, ❌ с доработками {}":
        "**Reviewed {} PRs: ✅ ready {}, ⏳ waiting {}, ❌ changes needed {}",
    "нечего":
        "nothing",
    "- {}: в ревью {}":
        "- {}: to review {}",
    "#{} лейбл {}":
        "#{} label {}",
    "{}\n**🛡️ Pullwarden** · комментариев к строкам: {}.":
        "{}\n**🛡️ Pullwarden** · line comments: {}.",
    "**Движок вернул ошибку:** {}":
        "**The engine returned an error:** {}",
    "Поток: {}":
        "Stream: {}",
    ", без вердикта {}":
        ", no verdict {}",
    "; пропущены: {}":
        "; skipped: {}",
    "#{} head {} уже проверен":
        "#{} head {} already reviewed",
    "вердикт {} → строка `<<<LABEL {}: {}>>>`":
        "verdict {} → line `<<<LABEL {}: {}>>>`",
    "=== {}: лог не получен: {}":
        "=== {}: log not received: {}",
    "**Ревью упало:** {}":
        "**The review failed:** {}",
    "# Ревью {}{}\n\n":
        "# Review {}{}\n\n",
    "#{} без новых коммитов с ревью {}":
        "#{} no new commits since the review {}",
    "[Unit]\nDescription=pullwarden: ревью PR\n\n[Service]\nType=oneshot\nExecStart={}\nEnvironment=PATH={}\n":
        "[Unit]\nDescription=pullwarden: PR review\n\n[Service]\nType=oneshot\nExecStart={}\nEnvironment=PATH={}\n",
    "[Unit]\nDescription=pullwarden: ревью PR по расписанию\n\n[Timer]\nOnCalendar={} *-*-* {:02d}:{:02d}:00\nPersistent=true\n\n[Install]\nWantedBy=timers.target\n":
        "[Unit]\nDescription=pullwarden: scheduled PR review\n\n[Timer]\nOnCalendar={} *-*-* {:02d}:{:02d}:00\nPersistent=true\n\n[Install]\nWantedBy=timers.target\n",
    "{}: снято":
        "{}: removed",
    "cron: строка добавлена в crontab":
        "cron: line added to crontab",
    "{}: установлено":
        "{}: installed",
    "cron: строка удалена":
        "cron: line removed",
    "время расписания «{}» — нужно ЧЧ:ММ":
        "schedule time \"{}\": HH:MM is required",
    "дни расписания: {}; можно {}":
        "schedule days: {}; allowed: {}",
    "{}: установлено ":
        "{}: installed ",
    "{}: `{}` не прошла: {}":
        "{}: `{}` failed: {}",
    "\nвозможно, нет пользовательской шины systemd (ssh/WSL): `loginctl enable-linger`":
        "\nthere may be no systemd user bus (ssh/WSL): `loginctl enable-linger`",
    "## Навыки\n\nПрименяй каждый к дифу PR, находки из них — в общие уровни и формат ниже.":
        "## Skills\n\nApply each to the PR diff; its findings use the common levels and format below.",
    "навык «{}» не найден: встроенные — {}; свой — путь к папке с SKILL.md":
        "skill \"{}\" not found: built in: {}; your own: a path to a folder with SKILL.md",
    "навык {}: нет файла {}":
        "skill {}: no file {}",
    "не разобрать значение в строке {}":
        "cannot parse the value on line {}",
    "значение {!r} не поддерживается редактором":
        "value {!r} is not supported by the editor",
    "готово, отчёт: {}":
        "done, report: {}",
    "прогон pullwarden уже идёт — смотри его ход: pullwarden watch":
        "a pullwarden run is already in progress, follow it: pullwarden watch",
    "✗ прогон дольше {} мин: останавливаю агентов ({})":
        "✗ the run exceeds {} min: stopping the agents ({})",
    "Прогон {} оборван по таймауту":
        "Run {} stopped by timeout",
    "Отчёт {} {} готов":
        "Report {} {} is ready",
    "Прогон {} запущен":
        "Run {} started",
    "Прогон {} неудачен: {}":
        "Run {} was unsuccessful: {}",
    "# ПРОГОН УПАЛ ({}, {})\n\n{}: {}\n\n## Ход прогона\n\n```\n{}```\n\n## Трассировка\n\n```\n{}```\n":
        "# RUN FAILED ({}, {})\n\n{}: {}\n\n## Progress\n\n```\n{}```\n\n## Traceback\n\n```\n{}```\n",
    "✗ прогон упал: {}":
        "✗ the run failed: {}",
    "Прогон {} упал: {}":
        "Run {} failed: {}",
    "движок «{}» не поддерживается, есть: {}":
        "engine \"{}\" is not supported, available: {}",
    "сбой сервера модели, повтор через {} с: {}":
        "model server failure, retrying in {} s: {}",
    "превышен лимит субагентов ({}): {}":
        "subagent limit exceeded ({}): {}",
    "claude завершился с кодом {} без ответа (таймаут {} с?)":
        "claude exited with code {} without an answer (timeout {} s?)",
    "сводка движком codex не поддерживается: в его песочнице нельзя оставить gh только на чтение — для сводки поставь первому репозиторию claude или opencode":
        "the codex engine does not support the summary: its sandbox cannot leave gh read-only, use claude or opencode for the first repository",
    "codex завершился с кодом {} без ответа":
        "codex exited with code {} without an answer",
    "opencode завершился с кодом {} без ответа":
        "opencode exited with code {} without an answer",
    "строка кода":
        "line",
    "прогон дольше {} мин":
        "run took longer than {} min",
    "укажи PR: 123, owner/name#123 или ссылку":
        "specify a PR: 123, owner/name#123 or a link",
    "fix за один вызов — PR одного репозитория":
        "fix takes PRs of one repository per call",
    "проверен":
        "reviewed",
    "не дочитан":
        "partly read",
    "время: 90s, 30m или 1h, а не «{}»":
        "time like 90s, 30m or 1h, not \"{}\"",
    "ВРЕМЯ":
        "TIME",
    "идёт другой прогон — ждать его (90s, 30m, 1h; без значения — до 2 часов)":
        "another run is in progress: wait for it (90s, 30m, 1h; no value means up to 2 hours)",
    "ответ одним JSON в stdout (для скриптов; docs/cli.md)":
        "answer as a single JSON on stdout (for scripts; docs/cli.md)",
    "123, owner/name#123 или ссылка на PR; можно несколько":
        "123, owner/name#123 or a PR link; several allowed",
    "с адресами PR: пропустить draft, лейблы-исключения и уже проверенный head — как при --all":
        "with PR addresses: skip drafts, excluded labels and an already reviewed head, as --all does",
    "123, owner/name#123 или ссылка на PR; один репозиторий":
        "123, owner/name#123 or a PR link; one repository",
    "открытые PR из конфига: автор, статус, проверен ли нынешний head":
        "open PRs of the configured repositories: author, status, whether the current head is reviewed",
    "прогоны: идёт, готово, частично, упал, прерван":
        "runs: running, done, partial, failed, interrupted",
    "сколько последних показать":
        "how many recent runs to show",
    "открыть отчёт: последний или по id из pullwarden runs":
        "open a report: the latest or by id from pullwarden runs",
    "id прогона; без него — последний":
        "run id; the latest if omitted",
    "укажи PR (123, owner/name#123, ссылка) или --all (отбор по новым коммитам, как по расписанию)":
        "specify PRs (123, owner/name#123, a link) or --all (PRs with new commits, as the schedule does)",
    "ревью {}":
        "review {}",
    "не id прогона: «{}» (смотри pullwarden runs)":
        "not a run id: \"{}\" (see pullwarden runs)",
    "у прогона {} нет JSON-итога":
        "run {} has no JSON result",
    "отчёта {} нет":
        "no report {}",
    "не адрес PR: «{}» (нужно N, owner/name#N или ссылка на PR)":
        "not a PR address: \"{}\" (use N, owner/name#N or a PR link)",
    "номер {} без репозитория: в конфиге несколько — укажи owner/name#N или --repo":
        "number {} has no repository and the config has several: use owner/name#N or --repo",
    "нет настройки {}; есть: {} (настройки репозитория — с --repo)":
        "no setting {}; available: {} (repository settings take --repo)",
    "нужен JSON-список, а не «{}»":
        "a JSON list is needed, not \"{}\"",
    "нужен JSON-объект, а не «{}»":
        "a JSON object is needed, not \"{}\"",
    "конфиг сейчас правит другой процесс: {}":
        "another process is editing the config: {}",
    "расписание в планировщике прежнее: pullwarden schedule install, чтобы применить":
        "the OS scheduler still has the old schedule: run pullwarden schedule install to apply",
    "нужно имя репозитория owner/name, а не «{}»":
        "a repository name owner/name is needed, not \"{}\"",
    "промпт: review_prompt, review_extra или fix_extra, а не «{}»":
        "prompt: review_prompt, review_extra or fix_extra, not \"{}\"",
    "область: local, project или user, а не «{}»":
        "scope: local, project or user, not \"{}\"",
    "у репозитория нет настройки {}; есть: {}":
        "repositories have no setting {}; available: {}",
    "нужно true или false, а не «{}»":
        "true or false is needed, not \"{}\"",
    "нужен список строк, а не «{}»":
        "a list of strings is needed, not \"{}\"",
    "нужно одно из: {}, а не «{}»":
        "one of {} is needed, not \"{}\"",
    "нужен JSON, а не «{}»":
        "JSON is needed, not \"{}\"",
    "добавлен {}":
        "added {}",
    "укажи настройку: schedule.time или с --repo — model":
        "name a setting: schedule.time, or model with --repo",
    "{}: вид {}, сейчас {}":
        "{}: kind {}, now {}",
    "убрано: {} (действует значение по умолчанию)":
        "removed: {} (the default applies)",
    "укажи путь к клону (add) или owner/name (remove)":
        "give a clone path (add) or owner/name (remove)",
    "укажи плагин: имя@маркетплейс":
        "name a plugin: name@marketplace",
    "конфиг: init, show; настройки — get, set, unset, options":
        "config: init, show; settings: get, set, unset, options",
    "настройка: schedule.time, team.me…; с --repo — поле репозитория (model)":
        "setting: schedule.time, team.me…; with --repo, a repository field (model)",
    "для set: строка, число, true/false; списки и таблицы — JSON":
        "for set: a string, number, true/false; lists and tables as JSON",
    "owner/name: настройка этого репозитория":
        "owner/name: a setting of this repository",
    "репозитории в конфиге: list, add ПУТЬ, remove owner/name --yes":
        "repositories in the config: list, add PATH, remove owner/name --yes",
    "add — путь к клону; remove — owner/name":
        "add: path to the clone; remove: owner/name",
    "add: owner/name, если origin не на GitHub":
        "add: owner/name if origin is not on GitHub",
    "remove: подтвердить удаление":
        "remove: confirm the removal",
    "плагины Claude Code для ревью: list, install ИМЯ@МАРКЕТПЛЕЙС":
        "Claude Code plugins for review: list, install NAME@MARKETPLACE",
    "плагин для install":
        "plugin to install",
    "куда ставить: local — только у меня в этом проекте, project — всей команде, user — во всех проектах":
        "where to install: local is just me in this project, project is the whole team, user is all my projects",
    "промпт: review — для PR, summary — сводки, init — свой файл из шаблона":
        "prompt: review for a PR, summary for the summary, init creates your own file from a template",
    "для init: review_prompt, review_extra или fix_extra":
        "for init: review_prompt, review_extra or fix_extra",
    "укажи значение: pullwarden config set {} ЗНАЧЕНИЕ":
        "give a value: pullwarden config set {} VALUE",
    "удаление {} из конфига: повтори с --yes (клон не трогается)":
        "removing {} from the config: repeat with --yes (the clone is not touched)",
    "ревью PR: по адресам или --all — отбор по новым коммитам":
        "review PRs: by address, or --all for PRs with new commits",
    "Запуски":
        "Runs",
    "Что происходит":
        "Status",
    "Настройки":
        "Settings",
    "Меню и справка":
        "Menu and help",
    "pullwarden {} — ревью PR и решение комментариев силами AI-агентов":
        "pullwarden {}: AI pull request review and review comment fixes",
    "Всё, что есть в меню, есть и командой. Подробно о команде: pullwarden help КОМАНДА":
        "Everything in the menu is also a command. Details on a command: pullwarden help COMMAND",
    "Примеры:":
        "Examples:",
    "# PR единственного репозитория конфига":
        "# a PR of the only configured repository",
    "# без записи в GitHub":
        "# without writing to GitHub",
    "Для скриптов: --json — один JSON в stdout, ход прогона — в stderr.":
        "For scripts: --json prints one JSON document on stdout; progress goes to stderr.",
    "Коды выхода: 0 сделано, 1 частично, 2 неверный вызов или окружение, 3 прогон упал, 4 таймаут, 5 идёт другой прогон, 130 прервано.":
        "Exit codes: 0 done, 1 partial, 2 bad call or environment, 3 run failed, 4 timeout, 5 another run in progress, 130 interrupted.",
    "Документация: docs/cli.md в репозитории pullwarden.":
        "Documentation: docs/cli.md in the pullwarden repository.",
    "нет команды {}; список: pullwarden help":
        "no command {}; see pullwarden help",
    "справка: обзор команд или подробно об одной":
        "help: an overview of commands or details on one",
    "КОМАНДА":
        "COMMAND",
    "Обзор с примерами и кодами выхода: pullwarden help":
        "Overview with examples and exit codes: pullwarden help",
    "Справка по командам":
        "Command help",
    "отчёта {} нет (смотри pullwarden runs)": "no report {} (see pullwarden runs)",
    "репозитория {} уже нет в конфиге": "repository {} is no longer in the config",
    "{} записан в конфиге отдельной таблицей — убери его вручную: {}": "{} is written as a separate table in the config; remove it by hand: {}",
    "PR для review: 123, owner/name#123 или ссылка": "PR for review: 123, owner/name#123 or a link",
    "сеть недоступна ({}), повтор через {} с": "network unavailable ({}), retrying in {} s",
    'Выбрать PR: автономно — ревью и решение по кругу':
        'Pick PRs: autonomous review and fix rounds',
    '✅ готов к слиянию':
        '✅ ready to merge',
    '⏳ ждёт другой PR':
        '⏳ waits for another PR',
    'модель не вывела вердикт':
        'the model gave no verdict',
    'ревью упало':
        'review failed',
    'PR закрыт или из форка':
        'PR closed or from a fork',
    'fix ничего не закоммитил — нужен человек':
        'fix committed nothing: needs a person',
    'fix не смог запушить правки':
        'fix could not push its edits',
    'круги кончились':
        'out of rounds',
    'не завершён':
        'not finished',
    '— круг {} из {}: ревью {}':
        '— round {} of {}: review {}',
    '— круг {}: решаю комментарии {}':
        '— round {}: fixing comments {}',
    'до готовности (не больше {})':
        'until ready (at most {})',
    'не больше {}':
        'at most {}',
    '# Автономный режим {}{}':
        '# Autonomous mode {}{}',
    ' (сухой режим: один круг)':
        ' (dry run: one round)',
    'Кругов: {}. Стоимость: ${:.2f}. Сливает человек: pullwarden останавливается на ✅.':
        'Rounds: {}. Cost: ${:.2f}. A person merges: pullwarden stops at ✅.',
    '| PR | Итог | Кругов | Коммиты |':
        '| PR | Outcome | Rounds | Commits |',
    'решение комментариев {}':
        'comment fixes {}',
    '- Круг {}: {}':
        '- Round {}: {}',
    'укажи --rounds N (не больше N кругов) или --until-ready (до готовности)':
        'specify --rounds N (at most N rounds) or --until-ready',
    'Сколько кругов «ревью → решение»? Число — не больше стольких, Enter — до готовности (не больше {}): ':
        'How many review → fix rounds? A number is the most to run, Enter runs until ready (at most {}): ',
    'нужно целое больше нуля или пусто':
        'need a whole number above zero, or nothing',
    'auto за один вызов — PR одного репозитория':
        'auto takes PRs of one repository per call',
    '# ревью и решение по кругу, не больше 3 кругов':
        '# review and fix in rounds, at most 3',
    'автономно: ревью и решение комментариев по кругу, пока PR не готов к слиянию или не кончились круги':
        'autonomous: review and fix review comments in rounds until the PR is ready to merge or the rounds run out',
    'не больше N кругов «ревью → решение»':
        'at most N review → fix rounds',
    'до готовности к слиянию (не больше {} кругов); без --rounds и --until-ready в терминале спросит':
        'until ready to merge (at most {} rounds); without --rounds and --until-ready it asks in a terminal',
    'один круг: ничего не публиковать, не коммитить и не пушить':
        'one round: publish, commit and push nothing',
    '\n### Часть {} из {}\n\nPR большой, и pullwarden поделил его по файлам на {} частей: каждую проверяет отдельный прогон, чтобы на длинном контексте не терялось внимание. Твоя часть — файлы из `.pullwarden-pr/parts/{}.txt`, их диф — `.pullwarden-pr/parts/{}.patch`. Прочитай их целиком и проверь по разделу «Что проверить», вместе с вызывающими. Остальные файлы PR проверяют другие части: читай их только как контекст и находки на них не ставь, если ошибка не в твоих файлах. CI, конфликты и оформление PR проверит финальный проход.\nЧто уже нашли прошлые части — `.pullwarden-pr/parts/found.md`: не повторяй; то же место с другим последствием — своей находкой с пометкой, что дополняешь.\nВыведи только блоки INLINE и NOTE и COVERAGE по своим файлам. Отчёт, COMMENT и LABEL не выводи — их соберёт финальный проход.\n':
        '\n### Part {} of {}\n\nThe PR is large, so pullwarden split it by files into {} parts: each is checked by a separate run, so that attention is not lost on a long context. Your part is the files from `.pullwarden-pr/parts/{}.txt`, their diff is `.pullwarden-pr/parts/{}.patch`. Read them in full and check them as described in "What to check", together with their callers. The other PR files are checked by other parts: read them only as context and do not put findings on them unless the error is in your files. CI, conflicts and the PR description are checked by the final pass.\nWhat previous parts already found is in `.pullwarden-pr/parts/found.md`: do not repeat it; the same place with a different consequence goes into your own finding, marked as an addition.\nOutput only INLINE and NOTE blocks and COVERAGE for your files. Do not output the report, COMMENT or LABEL: the final pass assembles them.\n',
    '\n### Финальный проход\n\nPR большой и уже проверен по частям ({}): все их находки — в `.pullwarden-pr/parts/found.md`, pullwarden опубликует их как есть. Весь код заново не читай. Сделай:\n1. Проверь то, что видно только по PR целиком: связи между частями (код одной вызывает, наследует или ломает код другой; обещанное в одной части не сделано в другой) и архитектурные решения PR в целом. Читай diff.patch и код точечно, под эти вопросы. Новые находки — блоками INLINE и NOTE; найденное частями не повторяй.\n2. Проверь CI, конфликты и оформление PR — части их не проверяли.\n3. Выведи отчёт, COMMENT со всеми находками — частей и своими, уровни и вердикт по общим правилам — и LABEL.\nВ COVERAGE напиши «всё»: недочитанное частями pullwarden учтёт сам.\n':
        '\n### Final pass\n\nThe PR is large and has already been checked in parts ({}): all their findings are in `.pullwarden-pr/parts/found.md`, and pullwarden will publish them as they are. Do not reread all the code. Do this:\n1. Check what is visible only across the whole PR: links between parts (code in one calls, extends or breaks code in another; something promised in one part is not done in another) and the architectural decisions of the PR as a whole. Read diff.patch and the code selectively, for these questions. New findings go in INLINE and NOTE blocks; do not repeat what the parts found.\n2. Check CI, conflicts and the PR description: the parts did not check them.\n3. Output the report, a COMMENT with all findings, the parts\' and yours, with levels and the verdict by the general rules, and LABEL.\nIn COVERAGE write "all": pullwarden accounts for what the parts did not read.\n',
    'пока ничего\n':
        'nothing yet\n',
    '  {}#{}: часть {} из {}':
        '  {}#{}: part {} of {}',
    '  {}#{}: финальный проход':
        '  {}#{}: final pass',
    'делить ревью на части по строк diff.patch с контекстом (0 — нет)':
        'split the review into parts of this many diff.patch lines, context included (0: no)',
    'частей на PR':
        'parts per PR',
}
