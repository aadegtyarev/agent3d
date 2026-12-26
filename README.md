# model-assembly-checker

Проверки изделия по его 3D-модели до изготовления, для агента. Проект описывает свои тела, состояния и операции в файле `checks.py`, а две команды отвечают в JSON:

- **`assembly-check`** — можно ли поставить, вынуть и обслужить: что пересекается по пути, где зазор меньше запаса на печать и допуски, что осталось неизвестным;
- **`strength-check`** — выдержит ли деталь нагрузку: линейно-упругий расчёт наибольшего растягивающего напряжения против предела.

Утилита не знает ни одного проекта: всё знание о конструкции лежит в `checks.py` самого проекта.

## С чего начать

- **Подключить утилиту к своему 3D-проекту** — [руководство](model_assembly_checker/project-guide.md): установка, минимальный `checks.py`, запуск, чтение ответа.
- **Посмотреть, как она работает,** — примеры ниже.

## Примеры

Нужны [uv](https://docs.astral.sh/uv/), Linux и Python 3.12 или новее.

```sh
uv sync --all-extras
uv run assembly-check --project examples/cassette --run-all       # только бруски, без CAD
uv run assembly-check --project examples/cassette --request drawer_any_side
uv run assembly-check --project examples/cassette --run-all --variant longer_tab
uv run assembly-check --project examples/rounded --run-all        # тела build123d и кэш деталей
uv run strength-check --project examples/beam --list
uv run strength-check --project examples/beam --case steady --body beam
uv run strength-check --project examples/beam --run-all --report strength.json   # все случаи
uv run strength-check --project examples/beam --run-all --since strength.json    # только изменившиеся
```

Случай `steady` отвечает `exceeded`, так и задумано: балка тонкая, а нагрузка велика.

## Разработка утилиты

```sh
uv run --all-extras python -m unittest discover -s tests -t .
uv run --all-extras python tools/sdd/check_specs.py
```

Без дополнений `cad` (build123d) и `strength` (gmsh, scikit-fem и решатель) тесты, которым они нужны, пропускаются.

## Документы

Требования и решения — [specs/](specs/README.md), устройство — [architecture/overview.md](specs/architecture/overview.md), состояние и дальнейшие шаги — [state.md](specs/state.md) и [plan.md](specs/plan.md).

## Лицензия

AGPL-3.0-or-later, текст — [LICENSE](LICENSE). Зависимости с ней совместимы: gmsh объявляет AGPLv3+, остальные — разрешительные лицензии, а ядро OpenCASCADE — LGPL-2.1 с исключением.
