import argparse
import base64
import io
import json
import os
import sys
import time
import numpy as np
import requests
import soundfile as sf

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import config
from lib.audio_utils import resample_to_48k

MODEL = "gemini-3.8-flash-tts"
UPLOAD_URL = "https://generativelanguage.googleapis.com/upload/v1beta/files"
CREATE_BATCH_URL = f"https://generativelanguage.googleapis.com/v1beta/models/{MODEL}:batchGenerateContent"


def upload_jsonl(session: requests.Session, filepath: str, display_name: str) -> str:
    data = open(filepath, "rb").read()
    num_bytes = len(data)
    headers = {
        "x-goog-api-key": config.API_KEY,
        "X-Goog-Upload-Protocol": "resumable",
        "X-Goog-Upload-Command": "start",
        "X-Goog-Upload-Header-Content-Length": str(num_bytes),
        "X-Goog-Upload-Header-Content-Type": "application/jsonl",
        "Content-Type": "application/json",
    }
    r1 = session.post(UPLOAD_URL, headers=headers, json={"file": {"display_name": display_name}}, proxies=config.PROXIES, timeout=60)
    r1.raise_for_status()
    upload_url = r1.headers["x-goog-upload-url"]

    r2 = session.post(
        upload_url,
        headers={
            "Content-Length": str(num_bytes),
            "X-Goog-Upload-Offset": "0",
            "X-Goog-Upload-Command": "upload, finalize",
        },
        data=data,
        proxies=config.PROXIES,
        timeout=120,
    )
    r2.raise_for_status()
    return r2.json()["file"]["name"]


def create_batch(session: requests.Session, file_name: str, display_name: str) -> dict:
    payload = {"batch": {"display_name": display_name, "input_config": {"file_name": file_name}}}
    r = session.post(
        CREATE_BATCH_URL,
        headers={"x-goog-api-key": config.API_KEY, "Content-Type": "application/json"},
        json=payload,
        proxies=config.PROXIES,
        timeout=60,
    )
    if r.status_code != 200:
        raise RuntimeError(f"Create batch HTTP {r.status_code}: {r.text[:600]}")
    return r.json()


def download_result_file(session: requests.Session, responses_file: str, out_jsonl: str):
    url = f"https://generativelanguage.googleapis.com/download/v1beta/{responses_file}:download?alt=media"
    with session.get(url, headers={"x-goog-api-key": config.API_KEY}, proxies=config.PROXIES, stream=True, timeout=300) as r:
        r.raise_for_status()
        with open(out_jsonl, "wb") as f:
            for chunk in r.iter_content(chunk_size=1024 * 1024):
                if chunk:
                    f.write(chunk)


def extract_wavs_from_jsonl(res_jsonl: str) -> tuple[int, int, int, int]:
    ok = err = in_tok = out_tok = 0
    with open(res_jsonl, encoding="utf-8") as f:
        for line in f:
            if not line.strip():
                continue
            obj = json.loads(line)
            key = obj.get("key") or obj.get("metadata", {}).get("key")
            resp = obj.get("response")
            if not resp:
                err += 1
                continue
            usage = resp.get("usageMetadata", {})
            in_tok += usage.get("promptTokenCount", 0)
            out_tok += usage.get("candidatesTokenCount", 0)
            cands = resp.get("candidates", [])
            if not cands:
                err += 1
                continue
            saved = False
            for p in cands[0].get("content", {}).get("parts", []):
                if "inlineData" in p:
                    raw = base64.b64decode(p["inlineData"]["data"])
                    if raw[:4] == b"RIFF":
                        y, sr = sf.read(io.BytesIO(raw), dtype="float32")
                        if y.ndim > 1:
                            y = y.mean(axis=1)
                    else:
                        y = np.frombuffer(raw, dtype=np.int16).astype(np.float32) / 32768.0
                        sr = 24000
                    y48 = resample_to_48k(y, sr)
                    rms = float(np.sqrt(np.mean(y48 ** 2))) + 1e-8
                    y48 = np.clip(y48 * (0.10 / rms), -0.98, 0.98)
                    sf.write(os.path.join(config.RU_RAW_DIR, f"{key}.wav"), y48, 48000, subtype="PCM_16")
                    ok += 1
                    saved = True
                    break
            if not saved:
                err += 1
    return ok, err, in_tok, out_tok


def load_state() -> dict:
    if os.path.exists(config.STATE_FILE):
        with open(config.STATE_FILE, encoding="utf-8") as f:
            return json.load(f)
    return {}


def save_state(state: dict):
    with open(config.STATE_FILE, "w", encoding="utf-8") as f:
        json.dump(state, f, indent=2, ensure_ascii=False)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--max-concurrent", type=int, default=8)
    parser.add_argument("--files", nargs="*")
    parser.add_argument("--prefix", type=str, default="")
    args = parser.parse_args()

    os.makedirs(config.RES_DIR, exist_ok=True)
    os.makedirs(config.RU_RAW_DIR, exist_ok=True)

    all_files = sorted(f for f in os.listdir(config.JSONL_DIR) if f.endswith(".jsonl"))
    if args.files:
        all_files = [f for f in all_files if f in args.files]
    if args.prefix:
        all_files = [f for f in all_files if args.prefix in f]

    state = load_state()
    sess = requests.Session()
    pending = [f for f in all_files if state.get(f, {}).get("status") != "EXTRACTED"]

    while pending or any(v.get("status") in ("RUNNING", "SUBMITTED") for k, v in state.items() if k in all_files):
        active = [k for k, v in state.items() if k in all_files and v.get("status") in ("RUNNING", "SUBMITTED")]
        while pending and len(active) < args.max_concurrent:
            fn = pending.pop(0)
            print(f"[SUBMIT] {fn}...", flush=True)
            file_name = upload_jsonl(sess, os.path.join(config.JSONL_DIR, fn), fn.replace(".jsonl", ""))
            batch_info = create_batch(sess, file_name, fn.replace(".jsonl", ""))
            state[fn] = {"status": "RUNNING", "batch_name": batch_info["name"]}
            save_state(state)
            active.append(fn)

        time.sleep(10)
        for fn in list(active):
            r = sess.get(
                f"https://generativelanguage.googleapis.com/v1beta/{state[fn]['batch_name']}",
                headers={"x-goog-api-key": config.API_KEY},
                proxies=config.PROXIES,
                timeout=60,
            )
            r.raise_for_status()
            st = r.json()
            bstate = st.get("metadata", {}).get("state") or st.get("state")
            if st.get("done") or bstate in ("BATCH_STATE_SUCCEEDED", "SUCCEEDED"):
                resp_file = st.get("response", {}).get("responsesFile") or st.get("metadata", {}).get("output", {}).get("responsesFile")
                out_jsonl = os.path.join(config.RES_DIR, fn.replace(".jsonl", "_result.jsonl"))
                download_result_file(sess, resp_file, out_jsonl)
                ok, err, in_tok, out_tok = extract_wavs_from_jsonl(out_jsonl)
                cost = (in_tok * 0.25 + out_tok * 4.50) / 1_000_000.0
                state[fn].update({"status": "EXTRACTED", "ok": ok, "err": err, "cost": round(cost, 4)})
                save_state(state)
                print(f"[DONE] {fn}: ok={ok}, err={err}, cost=${cost:.4f}", flush=True)
            elif bstate in ("BATCH_STATE_FAILED", "FAILED", "CANCELLED"):
                state[fn]["status"] = "FAILED"
                save_state(state)
                print(f"[FAILED] {fn}", flush=True)

    tot_ok = sum(v.get("ok", 0) for v in state.values())
    tot_err = sum(v.get("err", 0) for v in state.values())
    tot_cost = sum(v.get("cost", 0.0) for v in state.values())
    print(f"\nALL BATCHES COMPLETE! ok={tot_ok}, err={tot_err}, total_cost=${tot_cost:.4f}")


if __name__ == "__main__":
    main()
