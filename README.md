# Miasma Chronicles — Русская закадровая озвучка (Gemini TTS)

Полная фанатская русская закадровая озвучка для игры **Miasma Chronicles** (версия **`1.1.1729.42704 (GOG)`**, Unreal Engine 4 + FMOD Studio 2.1.15), созданная с использованием **Google Gemini API** (`gemini-3.8-flash-tts` + `gemini-3.5-flash-lite`) на базе официальных русских субтитров.

## Что озвучено (100% игры)
- **Dialogue.bank — 6,229 слотов** (`5,385` базовых реплик + `844` автоматически синхронизированных дубликатов и `_v2`/`_v3` вариантов):
  - Все сюжетные диалоги и 3D-катсцены (`DP_*`, 4,515 реплик)
  - Все боевые, торговые и реакционные реплики (`BARKS`, 763 реплики)
  - Весь Кодекс и обучение (`Codex_Narrator`, 49 записей)
- **Music.bank — все 3 сюжетных 2D-ролика** (6-канальный 5.1-микс, центральный канал `FC`, последовательная раскладка без наложения фраз):
  - **Intro** (`Miasma_Intro2D_6ch FullMix` — 20 реплик)
  - **Revelation** (`Miasma_Revelation2D_DX_6ch` — 14 реплик)
  - **Ending** (`Miasma_End2D_6ch FullMix_v2` — 25 реплик)
- **Miasma-WindowsNoEditor_99_P.pak** — патч таймингов `SoundDuration` в **788** диалоговых `.uexp` ассетах (**4,698** узлов), чтобы длинные русские фразы доигрывали до конца без обрезки и наложения.
- **Формат микса:** закадровая озвучка (`55% RU / 30% EN` с плавным дакингом оригинала за `0.15 с`), 26 студийных голосов Gemini TTS.

---

## Установка готовой озвучки (для игроков)

> **Совместимая версия игры:** `1.1.1729.42704 (GOG)`

1. Скачайте архив `MiasmaChronicles_RU_Voiceover_v1.0.zip` из раздела **[Releases](https://github.com/VVi3ard/miasma-chronicles-ru-voiceover/releases)**.
2. *(Рекомендуется)* Сделайте резервные копии оригинальных файлов игры:
   - `Miasma\Content\FMOD\Desktop\Dialogue.bank`
   - `Miasma\Content\FMOD\Desktop\Music.bank`
3. Распакуйте содержимое архива в **корневую папку игры** (туда, где лежит папка `Miasma`) с заменой файлов:
   - `Miasma\Content\FMOD\Desktop\Dialogue.bank`
   - `Miasma\Content\FMOD\Desktop\Music.bank`
   - `Miasma\Content\Paks\Miasma-WindowsNoEditor_99_P.pak`
4. Запустите игру и включите русские субтитры в настройках.

**Удаление:** верните оригинальные `Dialogue.bank` и `Music.bank` из бэкапа (или проверьте целостность файлов в Steam/Epic) и удалите `Miasma-WindowsNoEditor_99_P.pak`.

---

## Внешние инструменты (для сборки из исходников)

| Инструмент | Назначение | Ссылка для скачивания |
|---|---|---|
| **Python 3.11+** | Среда выполнения скриптов | https://www.python.org/downloads/ |
| **Google Gemini API (`GEMINI_API_KEY`)** | Синтез речи (`gemini-3.8-flash-tts` Batch API) и аудио-классификация NPC (`gemini-3.5-flash-lite`) | https://aistudio.google.com/apikey |
| **FMOD Engine / Studio API 2.01 (`fsbankcl.exe`)** | Кодирование Vorbis и сборка FSB5-банков (**обязательно ветка 2.01** — игра использует `fmod.dll 2.1.15`, старые/новые версии дают несовместимый заголовок) | https://www.fmod.com/download |
| **vgmstream (`vgmstream-cli`)** | Извлечение и проверка WAV-дорожек из `.bank` / FSB5 | https://github.com/vgmstream/vgmstream/releases |

*(Дополнительно для первичного извлечения текстовых таблиц `.locres` / `dialogue_audio_map.tsv` из UE4 использовались стандартные парсеры UE4 `.pak`/`.locres`.)*

---

## Сборка из исходников (Pipeline)

### 1. Подготовка окружения
```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
copy .env.example .env
```
Заполните `.env`:
- `GEMINI_API_KEY` — ключ Google AI Studio.
- `HTTP_PROXY` / `HTTPS_PROXY` — **прокси для доступа к Gemini API** (если из вашего региона API недоступен напрямую, укажите в формате `http://user:pass@host:port` или `http://host:port`; если доступ прямой — оставьте пустым).
- `GAME_DIR`, `WORK_DIR`, `FSBANKCL_PATH`, `VGMSTREAM_PATH` — пути к игре, рабочей папке и внешним утилитам.

Скопируйте оригинальные `Dialogue.bank` и `Music.bank` в `%WORK_DIR%\Desktop\`.

### 2. Пошаговый запуск
```powershell
# 1. Извлечь реальных спикеров из .uexp внутри Miasma-WindowsNoEditor.pak (99.9% покрытие)
python scripts/01_build_cast_registry.py

# 2. Классифицировать 271 эпизодического NPC (M / F / ROBOT) через gemini-3.5-flash-lite
python scripts/02_classify_minor_npcs.py

# 3. Извлечь оригиналы через vgmstream-cli и сформировать JSONL-батчи под 26 голосов (cast_config.json)
python scripts/03_prepare_batches.py

# 4. Запустить синтез через Gemini Batch API (gemini-3.8-flash-tts, ~2.7$ за всю игру)
python scripts/04_run_batches.py --max-concurrent 8

# 5. Смикшировать (55% RU / 30% EN), закодировать через fsbankcl.exe и собрать Dialogue.bank
python scripts/05_pack_dialogue_bank.py --fg-gain 0.55 --bg-low 0.30 --deploy

# 6. Пропатчить SoundDuration в диалоговых .uexp и собрать Miasma-WindowsNoEditor_99_P.pak
python scripts/06_patch_durations_pak.py

# 7. Запаковать 3 сюжетных 2D-ролика (5.1) в Music.bank
python scripts/07_patch_music_2d_cutscenes.py --deploy
```

---

## Каст голосов (`cast_config.json`)
- **Отряд:** `Elvis` (`Iapetus`), `Diggs` (`Puck`), `Jade` (`Zephyr`), `BhaMahdi` (`Gacrux`)
- **Торговцы:** `Vyse` (`Rasalgethi`), `Bertha` (`Laomedeia`), `Halligun` (`Orus`), `Bodin` (`Sadaltager`)
- **Ключевые сюжетные герои:** `Mason` (`Algenib`), `Quendyl` (`Fenrir`), `Maxis` (`Charon`), `DieselD` (`Alnilam`), `Romulus` (`Algieba`), `Beta` (`Enceladus`), `Faye` (`Kore`), `Hera` (`Gacrux`), `AxelTexaco` (`Sadachbia`), и др.
- **Эпизодические NPC (271 шт.):** распределены по аудио-классификации на пулы `M` (`Umbriel` / `Zubenelgenubi`), `F` (`Callirrhoe` / `Sulafat`), `ROBOT` (`Schedar`).

---

## Отказ от ответственности
Это фанатский некоммерческий проект. В репозитории не содержатся оригинальные ресурсы, аудиофайлы или исполняемые файлы игры *Miasma Chronicles*. Все права на игру принадлежат их законным правообладателям.
