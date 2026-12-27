# Локальные модели

В репозиторий входят два файла весов из OpenCV Zoo и тексты их лицензий. Обработчик загружает веса с диска сервера. В браузер они не передаются. Перед запуском сверьте хеши по [манифесту](../manifest.sha256).

| Модель | Файл | Назначение | Лицензия |
| --- | --- | --- | --- |
| [YuNet](https://github.com/opencv/opencv_zoo/tree/main/models/face_detection_yunet) | `models/face_detection_yunet_2023mar.onnx` | Лица и пять точек | [MIT](../licenses/YuNet-MIT.txt) |
| [SFace](https://github.com/opencv/opencv_zoo/tree/main/models/face_recognition_sface) | `models/face_recognition_sface_2021dec.onnx` | Вектор из 128 признаков | [Apache 2.0](../licenses/SFace-Apache-2.0.txt) |

Проверка комплекта выполняется командой `sha256sum -c manifest.sha256`. Для установки из разрешённой резервной копии укажите каталог поставки в переменной `SOURCE`. В нём должны быть подкаталоги `models` и `licenses`.

```bash
SOURCE=/path/to/authorized-bundle
install -Dm644 "$SOURCE/models/face_detection_yunet_2023mar.onnx" models/face_detection_yunet_2023mar.onnx
install -Dm644 "$SOURCE/models/face_recognition_sface_2021dec.onnx" models/face_recognition_sface_2021dec.onnx
install -Dm644 "$SOURCE/licenses/YuNet-MIT.txt" licenses/YuNet-MIT.txt
install -Dm644 "$SOURCE/licenses/SFace-Apache-2.0.txt" licenses/SFace-Apache-2.0.txt
sha256sum -c manifest.sha256 && docker compose restart worker
```

Обработчик на CPU использует OpenCV DNN, `opencv-python-headless==4.14.0.94`. Он проверяет оба SHA-256 до загрузки и создаёт по одному объекту каждой модели на процесс. При проблеме продолжает строить превью и сообщает причину. Ручная разметка и поиск доступны. Для ранее импортированных кадров без разметки используйте «Повторить» в пакете.

**Группировка по умолчанию экспериментальная.** Пороги автоматического предложения имён для вашей организации пока не проверены. Для их включения после независимой проверки скопируйте `config/thresholds.example.json` в `config/thresholds.json`, укажите проверенные значения для этой версии и только затем установите `validated` в `true`. В `.env` задайте `CALIBRATION=/app/config/thresholds.json`. Выполните `docker compose up -d --force-recreate worker` и сохраните настройки нужного архива для пересчёта. Ни один результат модели не публикуется без решения человека.

## Как проверить распознавание

Для проверки одного разрешённого изображения установите зависимости из корня проекта командой [`bash ops/prepare.sh`](../ops/prepare.sh), затем выполните команду ниже.

```bash
.venv/bin/python backend/evaluate.py /path/to/authorized-portrait.jpg
```

Контрольный эксперимент использовал [ORL Database of Faces](https://www.cl.cam.ac.uk/research/dtg/attarchive/facedatabase.html). Для повторения нужен локальный архив ORL, полученный с разрешением на такое использование. Портреты не входят в репозиторий. При потоковом чтении снимки обрабатываются в памяти.

```bash
gzip -dc /path/to/att_faces.tar.Z | OPENBLAS_NUM_THREADS=1 .venv/bin/python backend/evaluate.py
```

[Результаты эксперимента](orl-results.json) приведены отдельно для штатной группировки и экспериментальных порогов. До включения именных предложений оцените ошибки на отдельных съёмках вашей организации.
