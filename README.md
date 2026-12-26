# model-assembly-checker

Проверки изделия по его 3D-модели до изготовления, для агента. Проект описывает свои тела, состояния и операции в файле `checks.py`, а две команды отвечают в JSON:

- **`assembly-check`** — можно ли поставить, вынуть и обслужить: что пересекается по пути, где зазор меньше запаса на печать и допуски, что осталось неизвестным;
- **`strength-check`** — выдержит ли деталь нагрузку: линейно-упругий расчёт наибольшего растягивающего напряжения против предела.

Утилита не знает ни одного проекта: всё знание о конструкции лежит в `checks.py` самого проекта.

**Новый 3D-проект начинается с [docs/project-guide.md](docs/project-guide.md):** подключение через uv, минимальный `checks.py`, что обязан дать проект, кэш деталей, когда что запускать, как читать ответ.

## Установка и тесты в этом репозитории

Нужны [uv](https://docs.astral.sh/uv/), Linux и Python 3.12 или новее.

```sh
uv sync --all-extras
uv run --all-extras python -m unittest discover -s tests -t .
python3 tools/sdd/check_specs.py     # метаданные спецификаций; нужен PyYAML
```

Без дополнений тесты, которым они нужны, пропускаются: `cad` — build123d, `strength` — gmsh, scikit-fem и решатель.

## Быстрый старт

```sh
uv run assembly-check --project examples/cassette --run-all       # только бруски, без CAD
uv run assembly-check --project examples/cassette --request drawer_any_side
uv run assembly-check --project examples/cassette --run-all --variant longer_tab
uv run assembly-check --project examples/rounded --run-all        # тела build123d и кэш деталей
uv run strength-check --project examples/beam --list
uv run strength-check --project examples/beam --case steady --body beam
```

В ответе последней команды `exceeded` — так и задумано: балка тонкая, а нагрузка велика.

## Как устроен проект пользователя

`checks.py` имеет `load() -> (scene, states, requests)`; по желанию `assemble(params)` с `PARAMETERS` и `VARIANTS`. Три понятия:

- **тело** (`Instance`) — устойчивый ID, габарит, при необходимости CAD-тело и то, из чего оно сделано (`Body`);
- **состояние** (`State`) — что установлено, что не помеха и почему остального нет (снятая крышка, отключённый разъём — это `absent`);
- **операция** (`Operation`) — путь группы из осевых шагов.

Запрос называет состояние, движущуюся группу, пути и порог объёма пересечения. Разъём — один запрос с шестью путями и `every_path=True`. Покупная деталь, в чертеже которой запас уже нарисован, получает `drawn_margin_mm`. Сечение, не сводимое к бруску (скруглённая батарея), задаётся телом.

## Как читать ответ

`blocked` — подтверждённое пересечение; `unknown` — решить нельзя; `at_risk` — зазор меньше запаса; `clear` — зазоры не меньше запаса. Ответ повторяет модель, состояние, группу, операцию и порог. Код возврата 0 означает только, что ответ получен; 1 — нет такого запроса или варианта; 2 — неверный запрос или `checks.py`.

## Границы

Пути — только осевые сдвиги: порядок всей сборки, рука, инструмент, гибкие провода и повороты не проверяются. Проверяется лишь то, что объявлено. Точность CAD-ядра не установлена; числа запаса типовые, их источники — в [requirements.md](specs/requirements.md). Прочность: одно тело, один случай нагрузки, линейная упругость; подробности — [strength-check.md](specs/product/strength-check.md).

## Документы

Требования и решения — [specs/](specs/README.md), устройство — [architecture/overview.md](specs/architecture/overview.md), состояние и дальнейшие шаги — [state.md](specs/state.md) и [plan.md](specs/plan.md).

## Лицензия

AGPL-3.0-or-later, текст — [LICENSE](LICENSE). Зависимости с ней совместимы: gmsh объявляет AGPLv3+, остальные — разрешительные лицензии, а ядро OpenCASCADE — LGPL-2.1 с исключением.
