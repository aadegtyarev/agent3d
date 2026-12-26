# Проверки сборки в новом 3D-проекте

Для агента, который разрабатывает изделие: корпус, робота, что угодно. Всё 3D в проекте проверяется model-assembly-checker. Проект хранит рядом с моделью один файл `checks.py`; из него читаются тела, состояния и операции, а две проверки отвечают: `assembly-check` — можно ли это собрать и обслужить, `strength-check` — выдержит ли деталь нагрузку.

## Подключение

Нужны [uv](https://docs.astral.sh/uv/), Linux (расчёт идёт в дочерних процессах через `fork`) и Python 3.12 или новее. Репозиторий на время разработки закрыт: нужен доступ к нему по `git`.

В корне проекта (если `pyproject.toml` ещё нет — сначала `uv init --bare`):

```sh
uv add --dev "model-assembly-checker[cad] @ git+https://github.com/aadegtyarev/model-assembly-checker"
```

Из локальной копии репозитория:

```sh
uv add --dev --editable /путь/к/model-assembly-checker --extra cad
```

Для расчёта прочности нужно ещё дополнение `strength`: `[cad,strength]` или второй `--extra strength`. Обновить из git:

```sh
uv lock --upgrade-package model-assembly-checker && uv sync
```

В `.gitignore` проекта добавьте `.cache/`.

## Минимальный `checks.py`

Файл работает как есть:

```python
"""Проверки сборки этого проекта: uv run assembly-check --run-all"""
from model_assembly_checker import Body, Instance, Operation, Scene, State, Step
from model_assembly_checker.assembly import cad
from model_assembly_checker.boxes import AXES
from model_assembly_checker.build import build

MODEL = "sensor-box"


def tray():
    return cad.box(0, 60, 0, 40, 0, 20) - cad.box(2, 58, 2, 38, 2, 21)


def board():
    return cad.box(10, 40, 10, 30, 5, 7)


def lid():
    return cad.box(0, 60, 0, 40, 20, 22)


PRINTED = Body(material="petg", made="printed", hole=False)
BODIES = {
    "tray": PRINTED,
    "lid": PRINTED,
    # Покупная деталь, размер взят не с образца.
    "board": Body(material="pcb_fr4", made="bought", measured=False),
}
VARIANTS = {"board_thicker": [dict(instance="board", axis="+Z", grow_mm=3.0)]}


def load():
    parts = build({"tray": tray, "board": board, "lid": lid})
    solids = [cad.solid(name, shape, BODIES[name]) for name, shape in parts.items()]
    # Разъём — брусок по габаритам: хватает шести чисел.
    plug = Instance("plug", (16, 24, 14, 22, 9, 14),
                    body=Body(material="bought_generic", made="bought"))
    scene = Scene(model=MODEL, instances=(*solids, plug))
    states = {"open": State("open", installed=("tray", "board", "plug"),
                            absent={"lid": "крышка снята"})}
    up = Step("+Z", 30)
    requests = {
        # Один разъём — один запрос: с каких сторон он подходит.
        "plug": dict(state="open", group=("plug",), limit_mm3=0, every_path=True,
                     paths=[Operation(side, (Step(side, 15),)) for side in AXES]),
        # Обслуживание: достаточно одного свободного пути.
        "service:board": dict(
            state="open", group=("board", "plug"), limit_mm3=0,
            paths=[Operation("вверх", (up,)),
                   Operation("сдвиг 2 мм, затем вверх",
                             (Step("+X", 2, mode="shift"), up))]),
    }
    return scene, states, requests
```

```sh
uv run assembly-check --list              # что объявлено
uv run assembly-check --run-all           # все проверки
uv run assembly-check --request plug      # один ответ целиком
```

`checks.py` ищется в текущей папке; иначе `--project папка` или `--project файл.py`. Его папка попадает в `sys.path`, поэтому модель рядом импортируется обычным `import`.

## Что обязан дать проект

- **Устойчивые ID.** `Instance.id` не меняется между ревизиями: по нему сравниваются отчёты и пишутся правки. `MODEL` — имя изделия без номера ревизии, иначе `--since` откажется сравнивать.
- **Все тела, включая покупные,** в одной системе координат, в миллиметрах.
- **Запрос** — `dict(state, group, paths, limit_mm3)` и при необходимости `every_path`, `scene` (своя сцена запроса из тел с теми же ID). `limit_mm3` — объём пересечения, который ещё не считается помехой; обычно 0 или 1.
- **Состояния.** `installed` — что стоит; `absent` — чего нет и почему; `excluded` — что стоит, но не помеха (провод, уезжающий вместе с модулем), и почему. Отключённый разъём — это `absent`. Каждое тело сцены должно быть в `installed` или в `absent`, иначе состояние отклоняется.
- **Из чего тело.** `Body(material=..., made="printed" | "bought" | "machined" | "virtual")`; ключи: печатные `petg`, `pla`, `abs`, `tpu`, покупные `bought_generic`, `pouch_cell`, `cell_18650`, `pcb_fr4` (`model_assembly_checker/materials.json`). Неизвестный материал не даёт «свободно». Для печатного `hole=True/False` — контакт по отверстию или по поверхности; `thread=True` — резьба.
- **`measured=False`**, если размер или положение не измерены: добавляется 1 мм (или `unmeasured_mm`). Если этот запас уже нарисован в самой модели — `drawn_margin_mm`, чтобы не считать его дважды.
- **CAD-тело** заводите через `cad.solid(id, shape, body)`: габарит и версия берутся из самой формы.
- **Настоящее сечение.** Скруглённую батарею задавайте телом, а не бруском: брусок цепляется за углы, которых нет. Брусок (только `bounds`, без `shape`) хорош там, где деталь и правда брусок.
- **Разъём — один запрос** с шестью путями и `every_path=True`; свободные стороны перечислены в `free_paths`.
- **Пути обслуживания:** группа, которая вынимается вместе, и пути по порядку предпочтения. `mode="shift"` только переставляет группу: участок сдвига не проверяется, а его конец проверяет следующая протяжка — поэтому путь не может кончаться сдвигом.
- **Прочность, если важна:** `joints`, `loads`, `limits` в `Scene`, пример — `examples/beam/checks.py`; запуск `uv run strength-check --case steady --body beam` (нужно дополнение `strength`). У тела в одном случае — одна нагрузка; каждая опора должна захватывать грани.

Дополнительно: `VARIANTS = {имя: [правки]}` — вопросы «что если» (`grow_mm` растит брусок, `move_mm` двигает любое тело); `assemble(params)` вместе с `PARAMETERS = {имя: описание}` — та же модель с другими размерами (`--params '{"wall": 3}'`).

## Кэш деталей и свои детали

`build({имя: функция})` строит независимые детали параллельно и берёт неизменившиеся из `.cache/` рядом с `checks.py`. Деталь перестраивается, когда меняется всё, до чего дотягивается её функция: код, значения по умолчанию, функции, константы и модули проекта, установленные пакеты. Строится каждый раз (о чём пишется в stderr) деталь, использующая то, за чем не уследить: класс проекта или его объект, модуль проекта, переданный как значение (а не `модуль.имя`), `getattr`/`eval`, файлы (`open`, `read_text`, `import_step`…), переменные окружения, время, случайные числа. Не отслеживаются файл, который читает за вас установленная библиотека, и список или словарь, изменённый внутри неё. Сомневаетесь — удалите `.cache/`.

Своя деталь (например, аккумулятор из двух цилиндров) — обычная функция Python, возвращающая тело; держите такие в `parts.py` проекта:

```python
# parts.py
import build123d as bd


def two_cells():
    cell = bd.Cylinder(9, 65, rotation=(0, 90, 0))
    return cell + bd.Pos(0, 18.5, 0) * cell
```

`from parts import two_cells` в `checks.py`, дальше `build({"battery": two_cells})`.

Модель из другой САПР читается из STEP там же: `bd.import_step("model.step")`, тела берутся через `.solids()`; ID им назначает `checks.py`.

## Когда запускать

```sh
uv run assembly-check --run-all --workers 8 --report checks.json   # полный прогон
uv run assembly-check --run-all --workers 8 --since checks.json    # после правки: только затронутое
```

- После каждой правки модели — `--since`.
- Перед публикацией и печатью — полный прогон.
- `--since` сам выполняет снова запросы, которые вы переписали в `checks.py`, а после обновления утилиты — все.

`results` называет итог каждого запроса и без `--report`; подробности — `--request имя`, для варианта они в `not_clear`. `--report` при повторном прогоне показывает в `changes`, что изменилось. Коды возврата: 0 — ответ получен (это не «всё свободно»: читайте `result`), 1 — нет такого запроса или варианта, 2 — ошибка в запросе или в `checks.py`, причина в `reason`.

## Как читать ответ

| `result` | Что значит | Что делать |
|---|---|---|
| `blocked` | подтверждённое пересечение: тела, поза, объём в `witnesses` | менять конструкцию или порядок сборки |
| `unknown` | решить нельзя: причина в `unresolved` | дать недостающее (материал, размер) или проверить иначе; это не «свободно» |
| `at_risk` | не пересекается, но зазор меньше нужного запаса: `risks` | увеличить зазор, измерить деталь или сознательно принять и записать это |
| `clear` | на этом пути зазоры не меньше запаса | — |

В запросе с несколькими путями `result` — лучший из них, по каждому — `paths`. `clearance_not_evaluated` — сколько пар судила только геометрия: у одного из тел нет `Body`, и запас к ним не применялся. Пары `threaded` (резьба) не считаются ни свободными, ни помехой.

## Чего проверки не доказывают

Порядок всей сборки, движение руки и инструмента, гибкие провода и повороты не проверяются; пути — только осевые сдвиги. Проверяются объявленные тела в объявленном состоянии: чего нет в `checks.py`, того нет и в ответе. Точность CAD-ядра не установлена, числа запаса — типовые, а не вашего принтера. Расчёт прочности — линейно-упругий, по одному телу.

## Блок в `AGENTS.md` проекта

```markdown
## Проверки сборки
- Всё 3D проверяется model-assembly-checker; правила — docs/project-guide.md в его репозитории.
- Новое тело, состояние или операцию обслуживания сразу вносите в `checks.py`: устойчивый ID, материал, `measured`, настоящее сечение.
- После правки модели: `uv run assembly-check --run-all --workers 8 --since checks.json`; перед публикацией и печатью: `uv run assembly-check --run-all --workers 8 --report checks.json`.
- `blocked` и `unknown` не считаются пройденными; принятые `at_risk` записывайте с причиной.
```
