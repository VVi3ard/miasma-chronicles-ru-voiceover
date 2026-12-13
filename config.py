import os


def _load_env(env_path: str) -> dict[str, str]:
    env: dict[str, str] = {}
    if not os.path.exists(env_path):
        return env
    with open(env_path, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            k, v = line.split("=", 1)
            env[k.strip()] = v.strip().strip('"').strip("'")
    return env


BASE_DIR = os.path.dirname(os.path.abspath(__file__))
_ENV = _load_env(os.path.join(BASE_DIR, ".env"))


def get_cfg(key: str, default: str = "") -> str:
    return os.environ.get(key) or _ENV.get(key) or default


API_KEY = get_cfg("GEMINI_API_KEY")
HTTP_PROXY = get_cfg("HTTP_PROXY")
HTTPS_PROXY = get_cfg("HTTPS_PROXY") or HTTP_PROXY
PROXIES = (
    {"http": HTTP_PROXY or HTTPS_PROXY, "https": HTTPS_PROXY or HTTP_PROXY}
    if (HTTP_PROXY or HTTPS_PROXY)
    else None
)

GAME_DIR = os.path.abspath(get_cfg("GAME_DIR", os.path.join(BASE_DIR, "game")))
WORK_DIR = os.path.abspath(get_cfg("WORK_DIR", os.path.join(BASE_DIR, "work")))

FSBANKCL = get_cfg("FSBANKCL_PATH", "fsbankcl.exe")
VGMSTREAM = get_cfg("VGMSTREAM_PATH", "vgmstream-cli.exe")

ORIG_PAK = os.path.join(GAME_DIR, "Miasma", "Content", "Paks", "Miasma-WindowsNoEditor.pak")
OUT_PATCH_PAK = os.path.join(GAME_DIR, "Miasma", "Content", "Paks", "Miasma-WindowsNoEditor_99_P.pak")
GAME_DIALOGUE_BANK = os.path.join(GAME_DIR, "Miasma", "Content", "FMOD", "Desktop", "Dialogue.bank")
GAME_MUSIC_BANK = os.path.join(GAME_DIR, "Miasma", "Content", "FMOD", "Desktop", "Music.bank")

BACKUP_DESKTOP_DIR = os.path.join(WORK_DIR, "Desktop")
ORIG_DIALOGUE_BANK = os.path.join(BACKUP_DESKTOP_DIR, "Dialogue.bank")
ORIG_MUSIC_BANK = os.path.join(BACKUP_DESKTOP_DIR, "Music.bank")

TEXT_DIR = os.path.join(WORK_DIR, "text")
DIALOGUES_DIR = os.path.join(WORK_DIR, "dialogues")
ORIG_WAV_DIR = os.path.join(DIALOGUES_DIR, "orig")
RU_RAW_DIR = os.path.join(DIALOGUES_DIR, "ru_raw")
MIXED_DIR = os.path.join(DIALOGUES_DIR, "mixed")
JSONL_DIR = os.path.join(DIALOGUES_DIR, "batch_jsonl")
RES_DIR = os.path.join(DIALOGUES_DIR, "batch_results")
STATE_FILE = os.path.join(DIALOGUES_DIR, "batch_state.json")
MANIFEST_TSV = os.path.join(DIALOGUES_DIR, "manifest.tsv")
BUILD_DIR = os.path.join(WORK_DIR, "build")
INTRO_DIR = os.path.join(WORK_DIR, "intro")
CAST_CONFIG_PATH = os.path.join(BASE_DIR, "cast_config.json")
