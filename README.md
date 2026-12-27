# agent3d

Проверки изделия по его 3D-модели до изготовления, для агента. Проект описывает свои тела, состояния и операции в файле `model3d.py`, а одна команда `agent3d` отвечает: программе в JSON, человеку тем же в тексте:

- **`list`** — что в проекте;
- **`check`** — можно ли поставить, вынуть и обслужить: что пересекается по пути, где зазор меньше запаса на печать и допуски, что осталось неизвестным и что стоит измерить первым;
- **`disassemble`** — в каком порядке изделие разбирается;
- **`challenge`** — перепроверка ответов перед печатью;
- **`rest`** — как изделие ложится на пол;
- **`drawings`** — [листы с размерами](agent3d/project-guide.md#чертежи-для-сверки), чтобы сверить напечатанные детали;
- **`picture`** — [картинка модели](agent3d/project-guide.md#картинка): с любой стороны, в разрезе, с найденным пересечением, листы из нескольких видов с подписями; без экрана;
- **`view`** — [одна HTML-страница](agent3d/project-guide.md#просмотр-в-3d), где модель крутят, режут и прячут тела, без сети;
- **`strength`** — выдержит ли деталь нагрузку: линейно-упругий расчёт наибольшего растягивающего напряжения против предела.

Утилита не знает ни одного проекта: всё знание о конструкции лежит в `model3d.py` самого проекта.

## С чего начать

- **Подключить утилиту к своему 3D-проекту** — [руководство](agent3d/project-guide.md): [с какого конца взяться](agent3d/project-guide.md#с-какого-конца-взяться), установка, минимальный `model3d.py`, запуск, чтение ответа.
- **Обновить её** — раздел [«После обновления»](agent3d/project-guide.md#после-обновления): что изменилось и что проверить в своём проекте.
- **Посмотреть, как она работает,** — примеры ниже.

## Примеры

Поддерживается только Linux на x86-64 (обычные компьютеры и серверы); ARM, например Raspberry Pi, не поддерживается. Нужны [uv](https://docs.astral.sh/uv/) и Python 3.12 или новее.

```sh
git clone https://github.com/aadegtyarev/agent3d && cd agent3d
uv sync --all-extras
uv run agent3d                                                  # с чего начать
uv run agent3d list --project examples/cassette                 # что объявлено
uv run agent3d check --project examples/cassette                # только бруски, без CAD
uv run agent3d check --project examples/cassette --request drawer_any_side
uv run agent3d check --project examples/cassette --variant longer_tab
uv run agent3d disassemble --project examples/cassette --state with_stop # порядок разборки
uv run agent3d check --project examples/rounded                 # тела build123d и кэш деталей
uv run agent3d drawings --project examples/rounded --out drawings   # листы с размерами печатных тел
uv run agent3d rest --project examples/rounded                  # как ложится на пол
uv run agent3d picture --project examples/rounded --cut Y=10 --out cut.png # картинка в разрезе
uv run agent3d view --project examples/rounded --state service --out rounded.html # крутить в браузере
uv run agent3d challenge --project examples/rounded             # перепроверка перед печатью
uv run agent3d strength --project examples/beam --case steady --body beam
uv run agent3d strength --project examples/beam --report strength.json   # все случаи
uv run agent3d strength --project examples/beam --since strength.json    # только изменившиеся
```

В терминале команды отвечают текстом, в трубу и в файл — тем же в JSON (`--json`, `--text`). Параметры с одним значением называются одинаково во всех командах — [таблица](agent3d/project-guide.md#командная-строка).

Проект может дать несколько моделей (`MODELS` в `model3d.py`), другую сборку (`--params`) и считать прочность параллельно (`--workers`) — см. [руководство](agent3d/project-guide.md#несколько-моделей).

Случай `steady` отвечает `exceeded`, так и задумано: балка тонкая, а нагрузка велика.

## Разработка утилиты

```sh
uv run --all-extras python -m unittest discover -s tests -t .
uv run --all-extras python tools/sdd/check_specs.py
```

Без дополнений `cad` (build123d) и `strength` (gmsh, scikit-fem и решатель) тесты, которым они нужны, пропускаются; тестам картинок нужно `picture` (PyVista).

## Документы

Требования и решения — [specs/](specs/README.md), устройство — [architecture/overview.md](specs/architecture/overview.md), состояние и дальнейшие шаги — [state.md](specs/state.md) и [plan.md](specs/plan.md).

## Лицензия

AGPL-3.0-or-later, текст — [LICENSE](LICENSE). Зависимости с ней совместимы: gmsh объявляет AGPLv3+, остальные — разрешительные лицензии, а ядро OpenCASCADE — LGPL-2.1 с исключением.
