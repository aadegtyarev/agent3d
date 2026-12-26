# Проверки сборки в новом 3D-проекте

Для разработчика изделия и его агента: корпус, робот, любая конструкция из деталей. Рядом с моделью лежит один файл `checks.py` с телами, состояниями и операциями. По нему отвечают две команды:

- `assembly-check` — можно ли изделие собрать и обслужить;
- `strength-check` — выдержит ли деталь нагрузку.

## Подключение

Нужны [uv](https://docs.astral.sh/uv/), Linux и Python 3.12 или новее. Репозиторий на время разработки закрыт: попросите у владельца доступ.

1. Если в проекте нет `pyproject.toml`, выполните в его корне `uv init --bare`.
2. Добавьте утилиту:

   ```sh
   uv add --dev "model-assembly-checker[cad] @ git+https://github.com/aadegtyarev/model-assembly-checker"
   ```

   Для расчёта прочности вместо `[cad]` укажите `[cad,strength]`.
3. Добавьте `.cache/` в `.gitignore` проекта.
4. Создайте `checks.py` по образцу ниже и выполните `uv run assembly-check --run-all`.
5. Перенесите в `AGENTS.md` проекта [блок из конца руководства](#блок-в-agentsmd-проекта).

Обновить утилиту:

```sh
uv lock --upgrade-package model-assembly-checker && uv sync
```

Подключить локальную копию вместо GitHub:

```sh
uv add --dev --editable /путь/к/model-assembly-checker --extra cad
```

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

### Тела

- **Все тела, включая покупные,** в одной системе координат, в миллиметрах.
- **Устойчивые ID.** `Instance.id` не меняется между ревизиями: по нему сравниваются отчёты. `MODEL` — имя изделия без номера ревизии, иначе `--since` откажется сравнивать.
- **Настоящая форма.** CAD-тело заводите через `cad.solid(id, shape, body)`: габарит и версия берутся из самой формы. Брусок (`Instance` только с `bounds`) годится, где деталь и правда брусок: скруглённая батарея, заданная бруском, цепляется за углы, которых у неё нет.
- **Из чего тело:** `Body(material=..., made=...)`.
  - `made` — `printed`, `bought`, `machined` или `virtual`.
  - Материалы: печатные `petg`, `pla`, `abs`, `tpu`; покупные `bought_generic`, `pouch_cell`, `cell_18650`, `pcb_fr4`. Полный список — `model_assembly_checker/materials.json`. С неизвестным материалом ответ не будет `clear`.
  - Для печатного тела `hole=True` — контакт по отверстию, `hole=False` — по поверхности. `thread=True` — резьба.
  - `measured=False` — размер или положение не измерены: к запасу добавляется 1 мм или ваше `unmeasured_mm`. Если этот запас уже нарисован в модели, укажите его в `drawn_margin_mm`, чтобы не считать дважды.

### Состояния

Состояние говорит о каждом теле сцены, иначе оно отклоняется:

- `installed` — что стоит;
- `absent` — чего нет и почему: снятая крышка, отключённый разъём.

Тело, которое стоит, но не помеха (провод, уезжающий вместе с модулем), назовите ещё и в `excluded`, с причиной.

### Запросы

Запрос — `dict(state, group, paths, limit_mm3)`: состояние, группа, которая движется вместе, её пути и объём пересечения, который ещё не считается помехой (обычно 0 или 1).

- **Обслуживание:** пути по порядку предпочтения, достаточно одного свободного.
- **Разъём:** один запрос с шестью путями и `every_path=True`; свободные стороны ответ перечислит в `free_paths`.
- **Сдвиг** `mode="shift"` только переставляет группу. Сам сдвиг не проверяется, а его конец проверяет следующий шаг, поэтому путь не может кончаться сдвигом.

### Имена

**Имена функций и констант уровня модуля уникальны во всём проекте:** `LID_WALL` и `TRAY_WALL`, а не `WALL` в каждом файле. Кэш ищет зависимости детали по именам, и правка чужой `WALL` зря перестроит и эту деталь. Устаревшей деталь от совпадения не станет.

## Что можно добавить

- **Варианты «что если»:** `VARIANTS = {имя: [правки]}`, запуск с `--variant имя`. `grow_mm` растит брусок, `move_mm` двигает любое тело.
- **Размеры как параметры:** `assemble(params)` вместе с `PARAMETERS = {имя: описание}`, запуск с `--params '{"wall": 3}'`.
- **Своя сцена запроса:** `scene` в запросе, из тел с теми же ID.
- **Прочность:** `joints`, `loads` и `limits` в `Scene`, пример — `examples/beam/checks.py`. Запуск: `uv run strength-check --case steady --body beam`. У тела в одном случае одна нагрузка; каждая опора должна захватывать грани.

## Кэш деталей и свои детали

`build({имя: функция})` строит детали параллельно и берёт неизменившиеся из `.cache/` рядом с `checks.py`. Деталь перестраивается, когда меняется то, от чего зависит её функция: код, константы, другие функции и модули проекта, установленные пакеты.

Каждый раз строится деталь, которая использует:

- класс проекта или его объект;
- `getattr`, `eval`, `dir`;
- файлы: `open`, `read_text`, `import_step` и подобное;
- переменные окружения, время, случайные числа, внешние команды.

Причину утилита пишет в stderr. Не заметит она только изменение файла, который читает установленная библиотека: в этом случае удалите `.cache/`.

Своя деталь (например, аккумулятор из двух цилиндров) — обычная функция Python, возвращающая тело; держите такие в `parts.py` проекта:

```python
# parts.py
import build123d as bd


def two_cells():
    cell = bd.Cylinder(9, 65, rotation=(0, 90, 0))
    return cell + bd.Pos(0, 18.5, 0) * cell
```

`from parts import two_cells` в `checks.py`, дальше `build({"battery": two_cells})`.

Модель из другой САПР читайте из STEP: `bd.import_step("model.step")`, тела — через `.solids()`. ID им назначает `checks.py`.

## Когда запускать

```sh
uv run assembly-check --run-all --workers 8 --report checks.json   # полный прогон
uv run assembly-check --run-all --workers 8 --since checks.json    # после правки: только затронутое
```

- **После каждой правки модели** — `--since`. Запросы, которые вы переписали в `checks.py`, он выполнит снова сам, а после обновления утилиты — все.
- **Перед публикацией и печатью** — полный прогон с `--report`. Если отчёт уже был, отличия от него — в `changes`.

Подробности одного запроса показывает `--request имя`, подробности варианта — `not_clear` в его ответе.

| Код возврата | Что значит |
|---|---|
| 0 | ответ получен; это не «всё свободно», читайте `result` |
| 1 | нет такого запроса или варианта |
| 2 | ошибка в команде или в `checks.py`, причина в `reason` |

## Как читать ответ

| `result` | Что значит | Что делать |
|---|---|---|
| `blocked` | подтверждённое пересечение: тела, поза, объём в `witnesses` | менять конструкцию или порядок сборки |
| `unknown` | решить нельзя: причина в `unresolved` | дать недостающее (материал, размер) или проверить иначе; это не «свободно» |
| `at_risk` | не пересекается, но зазор меньше нужного запаса: `risks` | увеличить зазор, измерить деталь или сознательно принять и записать это |
| `clear` | на этом пути зазоры не меньше запаса | — |

- Если путей несколько, `result` — лучший из них, а каждый по отдельности — в `paths`.
- `clearance_not_evaluated` — число пар, где у одного из тел нет `Body`: запас к ним не применялся, судила только геометрия.
- `threaded` — резьбовые пары: они не считаются ни свободными, ни помехой.

## Чего проверки не доказывают

- **Движение** — только прямые сдвиги вдоль осей. Повороты, порядок всей сборки, рука, инструмент и гибкие провода не проверяются.
- **Полнота** — проверяется только то, что объявлено в `checks.py`.
- **Точность** — запасы типовые, а не вашего принтера; погрешность CAD-ядра не установлена.
- **Прочность** — упругий расчёт одного тела в одном случае нагрузки.

## Блок в `AGENTS.md` проекта

```markdown
## Проверки сборки
- Всё 3D проверяется model-assembly-checker; правила — docs/project-guide.md в его репозитории.
- Новое тело, состояние или операцию обслуживания сразу вносите в `checks.py`: устойчивый ID, материал, `measured`, настоящее сечение.
- Имена функций и констант уровня модуля уникальны во всём проекте: `LID_WALL`, а не `WALL` в каждом файле.
- После правки модели: `uv run assembly-check --run-all --workers 8 --since checks.json`; перед публикацией и печатью: `uv run assembly-check --run-all --workers 8 --report checks.json`.
- `blocked` и `unknown` не считаются пройденными; принятые `at_risk` записывайте с причиной.
```
