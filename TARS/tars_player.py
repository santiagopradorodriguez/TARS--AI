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
    from tars_rutas import recurso_tars, ruta_estado, ruta_runtime
except ImportError as exc:
    print(f"[TARS] No pude importar tars_rutas ({exc}); uso rutas basicas.", file=sys.stderr)

    def _config_dir_fallback():
        return os.environ.get("TARS_CONFIG_DIR") or os.path.expanduser("~/.gemini/config")

    def recurso_tars(nombre, extra=()):
        configuracion = _config_dir_fallback()
        for ruta in (os.path.join(BASE_DIR, nombre), os.path.join(configuracion, nombre)):
            if os.path.exists(ruta):
                return ruta
        return os.path.join(BASE_DIR, nombre)

    def ruta_estado():
        return os.path.join(_config_dir_fallback(), "tars_state.json")

    def ruta_runtime(nombre):
        import tempfile
        base = os.environ.get("XDG_RUNTIME_DIR")
        carpeta = os.path.join(base, "tars") if base and os.path.isdir(base) else os.path.join(tempfile.gettempdir(), f"tars_runtime_{os.getuid() if hasattr(os, 'getuid') else 0}")
        os.makedirs(carpeta, mode=0o700, exist_ok=True)
        return os.path.join(carpeta, os.path.basename(nombre))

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
    try:
        subprocess.run(
            ["paplay", f"--volume={pa_vol}", path],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
    except OSError:
        pass

def cleanup(signum=None, frame=None):
    if os.path.exists(LOCK_FILE):
        try:
            with open(LOCK_FILE, "r", encoding="utf-8") as f:
                owner = f.read().strip()
            if not owner or owner == str(os.getpid()):
                os.remove(LOCK_FILE)
        except Exception:
            pass
    if signum is not None:
        sys.exit(0)

def main():
    signal.signal(signal.SIGINT, cleanup)
    signal.signal(signal.SIGTERM, cleanup)
    audio_file = sys.argv[1] if len(sys.argv) > 1 else AUDIO_FILE

    muted, vol_pct = get_pc_voice_audio_settings()
    if muted or vol_pct <= 0:
        cleanup()
        return

    try:
        # Interrumpir cualquier instancia previa de paplay/ffplay que haya quedado ejecutándose
        for pat in ("paplay.*antigravity_response", "ffplay.*antigravity_response"):
            try:
                subprocess.run(["pkill", "-9", "-f", pat],
                               stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=2)
            except Exception:
                pass

        fd = os.open(LOCK_FILE, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                f.write(str(os.getpid()))
        except Exception:
            try:
                os.close(fd)
            except OSError:
                pass
            raise
        
        # Only play chime if it's the main antigravity response
        if "antigravity_response" in audio_file and os.path.exists(CHIME_FILE):
            _play_wav(CHIME_FILE, vol_pct)
            time.sleep(0.1)
            
        if os.path.exists(audio_file):
            # Usar paplay si es WAV, ffplay si es mp3
            if audio_file.endswith(".wav"):
                _play_wav(audio_file, vol_pct)
            else:
                try:
                    subprocess.run(["ffplay", "-nodisp", "-autoexit", "-volume", str(vol_pct), audio_file],
                                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                except OSError:
                    pass
            
        if "antigravity_response" in audio_file:
            turn_cue = recurso_tars("tars_your_turn.wav")
            if os.path.exists(turn_cue):
                _play_wav(turn_cue, vol_pct)
    finally:
        cleanup()

if __name__ == "__main__":
    main()
