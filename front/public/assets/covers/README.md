# Обложки сборов и запросов помощи

Сюда кладутся файлы с ровно такими именами. `seed.py` прописывает в базу пути
вида `/assets/covers/<имя>.jpg`, фронт отдаёт их со своего домена.

Требования: **JPG, горизонтальные, ~1200x750** (обрезается по центру в 800x500),
до ~300 КБ на файл. Если файла нет — карточка просто покажет цветной тинт темы,
ничего не сломается.

## Сборы (по темам)

| файл | поисковый запрос | о чём карточка |
|---|---|---|
| `eco.jpg` | volunteers cleaning park litter | субботник, уборка парка |
| `elderly.jpg` | volunteer helping elderly woman | навестить одиноких пожилых |
| `animals.jpg` | animal shelter dog volunteer | день в приюте для животных |
| `blood.jpg` | blood donation donor arm | день донора |
| `edu.jpg` | volunteer teaching children classroom | занятия с детьми |
| `trees.jpg` | volunteers planting tree sapling | посадка деревьев |
| `homeless.jpg` | volunteers serving hot meals shelter | горячие обеды, пункт обогрева |
| `medical.jpg` | nurse helping patient hospital corridor | сопровождение в больницу |
| `disaster.jpg` | flood relief volunteers sandbags | помощь после паводка |
| `sport.jpg` | charity run marathon runners street | благотворительный забег |
| `culture.jpg` | children reading books library | книжный фестиваль |
| `it.jpg` | senior person learning laptop computer | цифровая грамотность для пожилых |

## Где искать

- **pexels.com** и **unsplash.com** — бесплатно, коммерческое использование разрешено,
  атрибуция не требуется. Качать кнопкой скачивания, размер «Medium» достаточно.
- Ключевые слова выше — английские: на них выдача заметно лучше, чем на русских.

Свободные CC-банки (Wikimedia Commons, Openverse) для этой задачи проверены и не подходят:
там энциклопедический и любительский материал, а не репортаж «волонтёры за работой».

## После добавления файлов

```bash
cd ~/erik/backend
docker compose up -d --build
docker compose exec backend flask seed-demo --reset
```

Фронт передеплоить отдельно — картинки лежат в его сборке.

## Варианты для витрины (`seed_showcase.py`)

Кроме `<тема>.jpg` у каждой темы есть варианты `<тема>-2.jpg … <тема>-N.jpg`, чтобы
карточки в ленте не повторялись. Число вариантов на тему задано в `COVER_COUNTS` в
`backend/seed_showcase.py` — при добавлении/удалении файла поправьте его.
Обложки вузов лежат в `../universities/<slug>.jpg`.

Все варианты — фото с unsplash.com (Unsplash License: бесплатно, коммерческое
использование разрешено, атрибуция не требуется), обрезаны по центру в 1200x750.
Это стоковые кадры, а не фото конкретных вузов или организаций.

Платформа не собирает деньги, вещи и продукты: на обложках — волонтёры за работой,
а не пункты сбора, коробки с вещами или пожертвования.
