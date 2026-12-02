# DataSwipe — дорожная карта

Дата: 2 декабря 2026. Порядок будущих модулей предварительный;
реализовывать только после отдельного согласования.

## Реализовано

- [x] Video Frame Labeling: GOOD/BAD, извлечение кадров, ZIP/CSV.
- [x] Preference Labeling: A/B, Skip, Undo, JSONL/CSV. Пользователь
  проверил 100 пар через CSV на физическом iPhone.

## Preference UX fixes

- [x] Убрано ограничение `accept` для preference file input; клиентская
  и серверная валидация JSONL/CSV сохранена.
- [x] Добавлено закрываемое окно `Labeling complete` с Exportable,
  Skipped, Download JSONL, Download CSV и Continue reviewing.
- [x] Последняя карточка остаётся доступной после завершения; окно не
  повторяется при редактировании или повторном входе.
- [x] JSONL MIME изменён с `application/x-ndjson` на
  `application/jsonl`; клиентский Blob нормализован, ожидаемое имя —
  `Test answers.jsonl`. CSV сохраняет имя `Test answers.csv`.
- [x] Пройдены Docker production build, Python compile, изолированный
  JSONL/CSV API smoke-test и проверка viewport 390×844 в обеих темах.
- [ ] На физическом iPhone подтвердить, что Safari позволяет выбрать
  `.jsonl` и сохраняет JSONL/CSV без двойного расширения. Эмуляция и
  desktop-проверка не заменяют этот тест.

## Кандидаты на следующие модули

| Режим | Вход | Действие | Выход / применение |
| --- | --- | --- | --- |
| Image Labeling | JPG/PNG/WebP или ZIP | GOOD/BAD | `filename,label` + изображения; классификация |
| Response Labeling (KTO) | `prompt,completion` | GOOD/BAD | `prompt,completion,label` (boolean) |
| Text Classification | CSV/JSONL с текстом | Две пользовательские категории | `text,label`; спам, тональность |
| Similarity Labeling | Пары изображений или текстов | SAME/DIFFERENT | идентификаторы пары, label |
| Multi-class Labeling | Изображения/тексты | До четырёх направлений | объект, label |
| Video Clip Labeling | Видео, длительность сегмента | Просмотр, свайп | `video,start_sec,end_sec,label` |
| Audio Labeling | Аудиофайлы или сегменты | Прослушивание, свайп | `audio,label` |

Предлагаемый приоритет: Image Labeling, Response Labeling, Text
Classification. Multi-class может стать настройкой существующих режимов,
а не отдельным пунктом меню. Вертикальные жесты могут конфликтовать с
прокруткой. Форматы будущих модулей предварительные и не являются
утверждёнными API-контрактами.

## Вне текущего scope

Bounding boxes и segmentation не планировать без отдельного решения. Не
добавлять обучение моделей, искусственные награды или лишнюю
платформенную сложность.
