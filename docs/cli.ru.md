# Командная строка pullwarden

Всё, что делает меню, есть и командой: pullwarden работает так же без меню — из терминала, скрипта, cron или CI. Здесь
полный справочник. Кратко — `pullwarden help`, подробно об одной команде — `pullwarden help КОМАНДА`.

[English version](cli.md)

## Содержание

- [Команды](#команды)
- [Адреса PR](#адреса-pr)
- [Флаги запусков](#флаги-запусков)
- [Коды выхода](#коды-выхода)
- [JSON](#json)
- [Настройки](#настройки)
- [Файлы](#файлы)
- [Скрипты и CI](#скрипты-и-ci)
- [Совместимость](#совместимость)

## Команды

### Запуски

| Команда | Что делает |
|---|---|
| `pullwarden review PR…` | Ревью ровно этих PR |
| `pullwarden review --all [--repo owner/name]` | Ревью PR, у которых ревью ещё не было или есть коммит новее последнего ревью |
| `pullwarden fix PR…` | Решить треды ревью: правки, пуш без force, ответы в треды. За вызов — PR одного репозитория |
| `pullwarden auto PR… --rounds N\|--until-ready` | Автономный режим: ревью, затем решение, затем снова ревью — круг за кругом, пока PR не готов к слиянию или не кончились круги. За вызов — PR одного репозитория. Без обоих флагов спросит в терминале |
| `pullwarden morning [--weekly]` | Полный прогон: ревью по отбору, трекер, недельные метрики, сводка. Так идёт по расписанию |
| `pullwarden morning --missed` | Запускается расписанием при входе в систему: если сегодняшний прогон по расписанию пропущен, спрашивает, запустить ли его |

Каждый прогон берёт замок: на машине идёт один прогон за раз. `--dry` ничего не публикует и не пушит, но **модель всё равно
запускает**, то есть тратит деньги.

### Что происходит

| Команда | Что делает |
|---|---|
| `pullwarden prs [--repo owner/name]` | Открытые PR из конфига: автор, лейбл статуса, проверен ли нынешний head |
| `pullwarden runs [--limit 20]` | Последние прогоны, новые первыми: id, статус, отчёт |
| `pullwarden report [ID]` | Открыть отчёт: последний или прогона `ID` из `pullwarden runs`. С `--json` — JSON-итог этого прогона |
| `pullwarden watch` | Ход текущего прогона (Ctrl+C — выйти, прогон продолжится) |
| `pullwarden doctor` | Проверка git, gh, движков, клонов, плагинов и трекера. Код 1, если чего-то не хватает |

### Настройки

| Команда | Что делает |
|---|---|
| `pullwarden config init [--lang en\|ru]` | Создать пример конфига |
| `pullwarden config show` | Показать конфиг. С `--json` — весь, со значениями по умолчанию |
| `pullwarden config get КЛЮЧ [--repo owner/name]` | Значение настройки |
| `pullwarden config set КЛЮЧ ЗНАЧЕНИЕ [--repo owner/name]` | Изменить настройку |
| `pullwarden config unset КЛЮЧ [--repo owner/name]` | Убрать настройку из файла: действует значение по умолчанию |
| `pullwarden config options КЛЮЧ [--repo owner/name]` | Вид настройки, текущее значение и варианты, которые предлагает меню |
| `pullwarden repo list` | Репозитории в конфиге |
| `pullwarden repo add ПУТЬ [--name owner/name]` | Добавить репозиторий по локальному клону. Имя берётся из `origin`, если не задано |
| `pullwarden repo remove owner/name --yes` | Убрать репозиторий из конфига. Клон не трогается никогда |
| `pullwarden plugin list [--repo owner/name]` | Плагины Claude Code, видимые в клоне, и какие из них берутся в ревью |
| `pullwarden plugin install ИМЯ@МАРКЕТПЛЕЙС [--scope local\|project\|user]` | Поставить плагин через `claude plugin install` и брать его в ревью |
| `pullwarden prompt init review_prompt\|review_extra\|fix_extra [--repo owner/name]` | Создать свой файл промпта из шаблона и прописать его в настройку. Существующий файл не затирается |
| `pullwarden prompt review --pr N` · `prompt summary` | Показать промпт |
| `pullwarden schedule install` · `show` · `remove` | Прогон в планировщике ОС |

### Меню и справка

| Команда | Что делает |
|---|---|
| `pullwarden` · `pullwarden menu` | Меню |
| `pullwarden help [КОМАНДА]` | Обзор команд или подробно об одной |

## Адреса PR

`review`, `fix` и `auto` принимают PR в трёх видах, несколько сразу, можно через запятую:

| Вид | Пример |
|---|---|
| Номер | `123` или `#123`: PR единственного репозитория конфига или репозитория из `--repo` |
| Репозиторий и номер | `owner/name#123` |
| Ссылка | `https://github.com/owner/name/pull/123` (всё после номера не важно) |

Репозиторий должен быть в конфиге, иначе — код 2. Регистр имени не важен, дубли убираются. `--prs 1,2` по-прежнему
работает и добавляется к адресам.

## Флаги запусков

У `review`, `fix`, `auto` и `morning`:

| Флаг | Смысл |
|---|---|
| `--dry` | Ничего не писать в GitHub. Модель всё равно запускается |
| `--open` | Открыть отчёт после прогона |
| `--json` | Один JSON-документ в stdout (см. [JSON](#json)) |
| `--wait [ВРЕМЯ]` | Идёт другой прогон — ждать его, а не выходить с кодом 5. `90s`, `30m`, `1h`: единица обязательна. Без значения — до 2 часов (потолок одного прогона). Очереди нет: кто из ждущих пойдёт первым, не гарантируется |

`--wait` забирает следующее слово как своё значение, поэтому адреса PR пишите до него: `review 12 --wait`, или
`--wait=30m`. `review --wait 12` завершится с кодом 2, а не примет PR 12 за двенадцать секунд.

Только у `review`:

| Флаг | Смысл |
|---|---|
| `--all` | Отбор как по расписанию: без draft, без лейблов-исключений, без PR без новых коммитов; не больше `max_prs` |
| `--if-new` | С адресами: пропустить PR по тем же правилам, что `--all` (draft, лейбл-исключение, этот head уже проверен), но без лимита `max_prs`. Для повторных событий на тот же коммит: они не оплачиваются дважды |

Только у `auto`:

| Флаг | Смысл |
|---|---|
| `--rounds N` | Не больше N кругов «ревью → решение» |
| `--until-ready` | До готовности к слиянию, но не больше 10 кругов: каждый круг платный, а ревью может находить новое без конца |

Без `--rounds` и `--until-ready` `auto` спрашивает в терминале (число или Enter — до готовности); с `--json` или без
терминала — код 2, а не ожидание ответа. Пункт меню запускает `auto` и спрашивает так же.

Круг — обычные `review` и `fix` тех PR, что ещё в цикле, со своими отчётами. После fix с запушенным коммитом следующее
ревью проверяет изменения с проверенного head. PR выходит из цикла, когда дальше нужен человек:

| `outcome` | Почему PR вышел из цикла |
|---|---|
| `ready` | Вердикт ✅. Сам pullwarden не сливает никогда: сливает человек |
| `waiting` | Вердикт ⏳: ждёт другой PR |
| `no_verdict` | Модель не вывела вердикт |
| `review_failed` | Ревью упало или движок вернул ошибку |
| `closed` | PR закрыт, слит или из форка |
| `stuck` | Fix ничего не закоммитил (все ответы — «не исправлено» или вопросы, или открытых тредов нет): новый круг увидел бы то же |
| `fix_failed` | Fix не запушил: не прошли проверки, пуш отклонён, ветку обновили и т. п. |
| `rounds_exhausted` | Круги кончились при вердикте ❌ |

`--dry` — один круг: ничего не опубликовано, и второй круг увидел бы тот же PR. Потолок времени — 2 часа на круг, а не
2 часа на весь цикл.

## Коды выхода

| Код | Значит | Примеры |
|---|---|---|
| 0 | Сделано | Ревью опубликовано, в том числе с вердиктом ❌; делать нечего; PR пропущен по `--if-new` |
| 1 | Сделано не всё | Один из PR упал; комментарий не опубликован; в fix не прошли проверки или пуш отклонён; `doctor` нашёл проблему |
| 2 | Неверный вызов или окружение | Нет репозитория, плохой адрес, сломан конфиг, неверное значение настройки, нет gh или движка |
| 3 | Прогон упал | Ошибка вне отдельного PR; сводка оборвалась |
| 4 | Таймаут | Прогон дольше 2 часов (`auto` — 2 часа на круг) |
| 5 | Занято | Идёт другой прогон, а `--wait` не задан или время вышло |
| 130 | Прервано | Ctrl+C |

Вердикт кодом не выражается: ❌ — успешное ревью, а не сбой. Чтобы уронить задачу CI на блокерах, читайте
`result.reviews[].verdict` из JSON.

## JSON

`--json` есть у всех команд, кроме `menu`, `help` и `watch`. С ним команда печатает в stdout ровно один JSON-документ
и больше ничего. Ход прогона — в stderr. Ошибки самого
разбора аргументов (неизвестный флаг) остаются текстом в stderr с кодом 2.

### Обёртка

Одинакова у всех команд:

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

| Поле | Смысл |
|---|---|
| `schema` | Версия формата. Внутри версии поля могут добавляться; переименовать или убрать поле — только с новой `schema` |
| `ok` | То же, что `exit_code == 0` |
| `run` | Только у запусков; у остальных команд `null`. `status`: `done`, `partial`, `failed`, `timeout`, `interrupted` |
| `result` | Данные команды, ниже. После сбоя — то, что успели сделать |
| `error` | `{"code", "message"}` при кодах 2, 3, 4, 5, 130. Коды: `bad_request`, `bad_config`, `environment`, `busy`, `crash`, `timeout`, `interrupted`. При коде 1 пусто: подробности в `result` |
| `report` | Markdown-отчёт. PR, issue и коммиты в нём — ссылки на GitHub, сохранённые дифы и потоки агента — ссылки `file://` |

Ключи и перечисления — английские при любом языке конфига; `message`, `detail` и текст отчёта — на языке конфига.

Этот же документ пишется рядом с отчётом, `reports/<id прогона>.json`, при любом исходе: это и есть история прогонов.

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
    "raw": "/…/сырой поток"
  }],
  "skipped": [{"repo": "owner/name", "number": 7, "reason": "already_reviewed", "detail": "#7 head abc1234 уже проверен"}],
  "report": "/…",
  "cost_usd": 2.15
}
```

| Поле | Значения |
|---|---|
| `status` | `done`, `failed`, `engine_error` |
| `verdict` | `merge` ✅, `wait` ⏳, `block` ❌, `none` (вердикт не найден) |
| `findings[].level` | `blocker` 🔴, `non_blocking` 🟡, `suggestion` 🔵, `unknown`. Находка без `path` — общее замечание |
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

| Поле | Значения |
|---|---|
| `status` | `done`, `nothing`, `skipped`, `rejected`, `checks_failed`, `failed`, `interrupted` |
| `reason` | `closed_or_fork`, `busy`, `worktree_left`, `symlinks`, `head_changed`, `pr_closed`, `branch_moved`, `push_rejected` |
| `threads[].decision` | `fixed`, `not_fixed`, `question` |
| `threads[].note` | Почему ответ не опубликован: `dry`, `rejected`, `file_moved`, `checks_failed` |

### auto

```json
"result": {
  "limit": 3,
  "prs": [{"repo": "owner/name", "number": 123, "title": "…", "outcome": "ready", "rounds": 2, "verdict": "merge",
           "commits": ["sha"]}],
  "rounds": [{"number": 1, "review": {…как у review…}, "fix": {…как у fix…}},
             {"number": 2, "review": {…}, "fix": null}],
  "report": "/…",
  "cost_usd": 4.9
}
```

| Поле | Значения |
|---|---|
| `limit` | `--rounds`; `0` — `--until-ready` |
| `prs[].outcome` | `ready`, `waiting`, `no_verdict`, `review_failed`, `closed`, `stuck`, `fix_failed`, `rounds_exhausted` (см. [Флаги запусков](#флаги-запусков)); `running` — только в прерванном прогоне |
| `prs[].verdict` | Вердикт последнего ревью, как у `review` |
| `prs[].commits` | Коммиты, запушенные кругами |
| `rounds[].fix` | `null`, если в этом круге fix не понадобился ни одному PR |

Как вердикт ❌ у `review`, итог не `ready` — не сбой: код 1 только если ревью или fix какого-то круга упали.

### morning

```json
"result": {"review": {…как у review…}, "summary": "…", "summary_error": "", "weekly": false, "summary_cost_usd": 0.4,
           "report": "/…", "cost_usd": 2.55}
```

### Остальные команды

| Команда | `result` |
|---|---|
| `prs` | `{"prs": [{"repo", "number", "title", "author", "draft", "created_at", "updated_at", "head", "labels", "status_label", "reviewed_at", "reviewed_head", "unread", "url"}]}`. Нынешний head проверен, если `head == reviewed_head`; непустой `unread` (файлы, которые ревью не дочитало) — проверен не полностью, следующий прогон дочитает |
| `runs` | `{"runs": [{"id", "kind", "status", "started_at", "finished_at", "dry", "exit_code", "report"}]}`. В `status` есть ещё `running`; у прогонов до появления JSON-итогов — `unknown` и `exit_code: null` |
| `report ID --json` | Сохранённый документ этого прогона как есть |
| `doctor` | `{"config": true, "checks": [{"what", "ok", "hint"}]}` |
| `config show` | Весь конфиг со значениями по умолчанию. В `tracker.token_cmd` — только программа, без аргументов |
| `config get` | `{"key", "repo", "value"}` |
| `config set` · `unset` | `{"key", "repo", "value", "notes"}`. `notes` — что сделать дальше, например переустановить расписание |
| `config options` | `{"key", "repo", "kind", "value", "options", "free"}`. `free` — принимается любое значение, а не только из `options` |
| `repo list` | `{"repos": [{"name", "path", "engine", "model", "label", "comment"}]}` |
| `repo add` · `remove` | `{"name"}` |
| `plugin list` | `{"plugins": [{"id", "path", "scope", "note", "enabled", "chosen"}]}` |
| `schedule show` | `{"kind", "time", "days", "cron", "files", "commands"}` |
| `schedule install` · `remove` | `{"message"}` |
| `config init` · `prompt init` | `{"path"}` — созданный файл |
| `plugin install` | `{"id", "scope", "message"}` |
| `prompt review` · `summary` | `{"text"}` — текст промпта |
| `morning --missed` | Без прогона: `{"missed": "not_due"}` (ничего не пропущено или сегодня уже спрашивали) или `{"missed": "declined"}`. При согласии — итог `morning` |

## Настройки

Без `--repo` ключ — `секция.ключ`: `ui.language`, `schedule.time`, `team.me`, `tracker.project` и так далее. С
`--repo owner/name` — поле репозитория: `model`, `max_prs`, `skip_labels`. Ключи — ровно поля конфига; неизвестный ключ —
ошибка со списком известных. Все ключи со значениями показывает `pullwarden config show --json`.

Значения:

| Вид | Как писать |
|---|---|
| Текст | как есть: `pullwarden config set --repo o/r model opus` |
| Число | `6`. Где ноль не имеет смысла (`max_prs`), он не принимается |
| Да/нет | `true` или `false` (ещё `yes/no`, `on/off`, `1/0`) |
| Время | `ЧЧ:ММ`; `9:05` станет `09:05` |
| Список | JSON `'["wip", "hold"]'` или через запятую `wip,hold` |
| Таблица, список таблиц | JSON: `pullwarden config set team.people '[{"github": "a", "name": "Аня"}]'` |
| Выбор | одно из `pullwarden config options КЛЮЧ` |

Неверное значение — код 2, файл не меняется. Запись меняет только значение: комментарии и порядок в файле остаются.
Две команды одновременно не теряют правку друг друга: запись идёт под замком файла конфига.

Смена `schedule.time` или `schedule.days` сама расписание ОС не переставляет: нужен `pullwarden schedule install`. Если
расписание стоит, команда об этом напомнит.

## Файлы

| Что | Где |
|---|---|
| Конфиг | `~/.config/pullwarden/config.toml` (`%APPDATA%\pullwarden` на Windows); другой каталог — `XDG_CONFIG_HOME`, другой файл — `PULLWARDEN_CONFIG` |
| Отчёты, итоги прогонов, сырые потоки агента | `~/.local/state/pullwarden/reports/` (`%LOCALAPPDATA%\pullwarden` на Windows); другой каталог — `XDG_STATE_HOME` |
| Замок прогона | `run.lock` рядом с `reports/` |
| Кэш списка PR | `~/.cache/pullwarden/`; другой каталог — `XDG_CACHE_HOME` |

`PULLWARDEN_NO_NOTIFY=1` выключает уведомления ОС (серверы, тесты).

## Скрипты и CI

Ревью PR и падение задачи на блокерах:

```bash
pullwarden review "$REPO#$PR" --if-new --wait 1h --json > result.json || exit $?
jq -e 'all(.result.reviews[]; .verdict != "block")' result.json   # падает при вердикте ❌
```

Значения события передавайте через переменные окружения, как выше, и никогда не вставляйте заголовок PR или ветку в
командную строку: они попадут в shell.

Задача GitHub Actions на своей машине, где уже есть клон, `gh` и движок:

```yaml
on:
  pull_request:
    types: [opened, synchronize, reopened, ready_for_review]
concurrency:
  group: pullwarden-${{ github.event.pull_request.number }}
  cancel-in-progress: false   # идущее ревью уже оплачено и публикует
jobs:
  review:
    runs-on: [self-hosted, pullwarden]
    if: github.event.pull_request.head.repo.full_name == github.repository   # без форков
    steps:
      - run: pullwarden review "$REPO#$PR" --if-new --wait 1h --json > result.json
        env:
          REPO: ${{ github.repository }}
          PR: ${{ github.event.pull_request.number }}
          PULLWARDEN_NO_NOTIFY: "1"
```

В JSON и отчётах — ваш приватный код: не выкладывайте их артефактом открытого репозитория.

Настройка с нуля без меню:

```bash
pullwarden config init --lang ru
pullwarden repo remove owner/repo --yes   # пример репозитория из init
pullwarden repo add ~/code/app
pullwarden config set team.me my-login
pullwarden config set --repo owner/app max_prs 3
pullwarden doctor
pullwarden review --all --dry
```

## Совместимость

Что изменилось для существующих скриптов по сравнению с версиями до JSON-итогов:

- Упавший прогон раньше давал код 0, теперь 3. Ошибка вызова кое-где давала 1, теперь 2.
- `schedule install` и `remove` во время прогона дают 5 вместо 1.
- `config init` поверх существующего конфига даёт 2 вместо 1.
- `report` без аргументов работает как раньше. `report ID` несуществующего прогона даёт 2 вместо 1.
