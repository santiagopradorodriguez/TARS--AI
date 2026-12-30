#!/usr/bin/env python3
import os
import sys
import time
import json
import signal
import subprocess

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
if BASE_DIR not in sys.path:
    sys.path.insert(0, BASE_DIR)

try:
    from tars_rutas import recurso_tars
except ImportError as exc:
    print(f"[TARS] No pude importar tars_rutas ({exc}); uso rutas basicas.", file=sys.stderr)

    def recurso_tars(nombre, extra=()):
        configuracion = os.environ.get("TARS_CONFIG_DIR") or os.path.expanduser("~/.gemini/config")
        for ruta in (os.path.join(BASE_DIR, nombre), os.path.join(configuracion, nombre)):
            if os.path.exists(ruta):
                return ruta
        return os.path.join(BASE_DIR, nombre)

from tars_rutas import ruta_estado, ruta_runtime
LOCK_FILE = ruta_runtime("tars_speaking.lock")
AUDIO_FILE = sys.argv[1] if len(sys.argv) > 1 else ruta_runtime("antigravity_response.mp3")

CHIME_FILE = recurso_tars("gemini_chime.wav")


def get_pc_voice_audio_settings():
    try:
        state_file = ruta_estado()
        if os.path.exists(state_file):
            with open(state_file, "r", encoding="utf-8") as f:
                data = json.load(f)
            if isinstance(data, dict):
                muted = bool(data.get("pc_audio_muted", False) or data.get("mute_pc_audio", False))
                vol = int(data.get("pc_voice_volume", 100))
                return muted, max(0, min(100, vol))
    except Exception:
        pass
    return False, 100


def _play_wav(path, vol_pct):
    pa_vol = int(round(65536 * max(0, min(100, vol_pct)) / 100.0))
    subprocess.run(
        ["paplay", f"--volume={pa_vol}", path],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )

def cleanup(signum=None, frame=None):
    if os.path.exists(LOCK_FILE):
        try:
            os.remove(LOCK_FILE)
        except Exception:
            pass
    if signum is not None:
        sys.exit(0)

signal.signal(signal.SIGINT, cleanup)
signal.signal(signal.SIGTERM, cleanup)

def main():
    muted, vol_pct = get_pc_voice_audio_settings()
    if muted or vol_pct <= 0:
        cleanup()
        return

    try:
        # Interrumpir cualquier instancia previa de paplay que haya quedado ejecutándose
        subprocess.run(["pkill", "-9", "-f", "paplay.*antigravity_response"],
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

        with open(LOCK_FILE, "w") as f:
            f.write(str(os.getpid()))
        
        # Only play chime if it's the main antigravity response
        if "antigravity_response" in AUDIO_FILE and os.path.exists(CHIME_FILE):
            _play_wav(CHIME_FILE, vol_pct)
            time.sleep(0.1)
            
        if os.path.exists(AUDIO_FILE):
            # Usar paplay si es WAV, ffplay si es mp3
            if AUDIO_FILE.endswith(".wav"):
                _play_wav(AUDIO_FILE, vol_pct)
            else:
                subprocess.run(["ffplay", "-nodisp", "-autoexit", "-volume", str(vol_pct), AUDIO_FILE],
                               stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            
        if "antigravity_response" in AUDIO_FILE:
            turn_cue = recurso_tars("tars_your_turn.wav")
            if os.path.exists(turn_cue):
                _play_wav(turn_cue, vol_pct)
    finally:
        cleanup()

if __name__ == "__main__":
    main()
