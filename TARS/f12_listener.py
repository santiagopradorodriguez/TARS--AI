#!/usr/bin/env python3
import time
import os
import json
import subprocess
import threading
import asyncio
import websockets
from pynput import keyboard

import sys
BASE_DIR = os.path.dirname(os.path.abspath(__file__))
if BASE_DIR not in sys.path:
    sys.path.insert(0, BASE_DIR)
from tars_rutas import guardar_llave_estado, python_tts, recurso_tars, ruta_estado, ruta_runtime

STATE_FILE = ruta_estado()
CANCEL_TONE = recurso_tars("tars_cancel_tone.wav")
RECORD_START_TONE = recurso_tars("tars_record_start.wav")
RECORD_END_TONE = recurso_tars("tars_record_end.wav")
CHIME_FILE = recurso_tars("gemini_chime.wav")

DICTATING_LOCK = ruta_runtime("tars_dictating.lock")
CHATGPT_DICTATING_LOCK = ruta_runtime("chatgpt_dictating.lock")
OPENCODE_DICTATING_LOCK = ruta_runtime("opencode_dictating.lock")
SPEAKING_LOCK = ruta_runtime("tars_speaking.lock")
CHATGPT_VOICE_WAV = ruta_runtime("chatgpt_voice.wav")
OPENCODE_VOICE_WAV = ruta_runtime("opencode_voice.wav")
FREEFALL_DICTATING_LOCK = ruta_runtime("freefall_dictating.lock")
FREEFALL_VOICE_WAV = ruta_runtime("freefall_voice.wav")
FREEFALL_CONSENT_FILE = os.path.join(os.path.dirname(STATE_FILE), "freefall_drive_consent.json")
FREEFALL_BIN = os.path.expanduser("~/.local/bin/freefall-fast")
AGY_BIN = os.path.expanduser("~/.local/bin/agy")
AGY_MODEL = "Gemini Helium (Low)"

_ctrl_held = set()
_ff_ptt_active = False
_ff_ptt_lock = threading.Lock()
_active_agy_proc = None
_active_agy_lock = threading.Lock()


def _resolver_python_whisper() -> str:
    env_py = os.environ.get("TARS_WHISPER_PYTHON", "").strip()
    if env_py and os.path.isfile(os.path.expanduser(env_py)):
        return os.path.expanduser(env_py)
    candidatos = [
        os.path.expanduser("~/repositorios/CosmicGenerator/venv/bin/python3"),
        python_tts(),
        sys.executable or "python3",
    ]
    for cand in candidatos:
        if cand and os.path.isfile(cand):
            return cand
    return sys.executable or "python3"


PYTHON_WHISPER = _resolver_python_whisper()

tap_times = []
tap_lock = threading.Lock()

def _spawn_reaped(cmd, **kwargs):
    """Lanza un subproceso y lo recolecta en un hilo daemon para evitar zombies."""
    proc = subprocess.Popen(cmd, **kwargs)
    def _reap():
        try:
            proc.wait()
        except Exception:
            pass
    threading.Thread(target=_reap, name="tars-reaper", daemon=True).start()
    return proc


def play_sound(path, fallback=CHIME_FILE):
    target = path if os.path.exists(path) else fallback
    if os.path.exists(target):
        try:
            _spawn_reaped(["paplay", target], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        except OSError:
            pass

def get_mode():
    try:
        if os.path.exists(STATE_FILE):
            with open(STATE_FILE, "r", encoding="utf-8") as f:
                data = json.load(f)
                return data.get("mode", "auto")
    except Exception:
        pass
    return "auto"

def set_mode(mode):
    try:
        guardar_llave_estado("mode", mode)
    except Exception:
        pass
    
    msg = ""
    if mode == "auto":
        msg = "Modo: Verde - Escucha Automatica"
    elif mode == "button":
        msg = "Modo: Amarillo - Solo Boton F12"
    elif mode == "off":
        msg = "Modo: Rojo - Silencio Total"
    
    try:
        subprocess.run(["notify-send", "TARS", msg, "-t", "2000"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=False, timeout=2)
    except Exception:
        pass

def is_target_key(key):
    vk = getattr(key, 'vk', None)
    return key in (keyboard.Key.f12, keyboard.Key.insert) or vk == 269025090 or str(key) == '<269025090>'

def get_active_window():
    try:
        out = subprocess.check_output(["xprop", "-root", "_NET_ACTIVE_WINDOW"], text=True, timeout=1.0)
        win_id = out.split("#")[-1].strip()
        if win_id and win_id != "0x0":
            wm_class = subprocess.check_output(["xprop", "-id", win_id, "WM_CLASS"], text=True, timeout=1.0).lower()
            wm_name = subprocess.check_output(["xprop", "-id", win_id, "WM_NAME"], text=True, timeout=1.0).lower()
            return wm_class + " " + wm_name
    except Exception:
        pass
    return ""

def is_antigravity_actually_recording():
    """Consulta directamente al DOM de Antigravity via DevTools CDP para saber si está grabando."""
    try:
        port_file = os.path.expanduser("~/.config/Antigravity/DevToolsActivePort")
        if not os.path.exists(port_file):
            return None
        with open(port_file, "r") as f:
            port = f.readline().strip()
        if not port:
            return None

        import urllib.request
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/json/list", timeout=0.8) as resp:
            targets = json.loads(resp.read().decode())
        page = next((t for t in targets if t.get("type") == "page"), None)
        if not page or not page.get("webSocketDebuggerUrl"):
            return None

        async def _check():
            async with websockets.connect(page["webSocketDebuggerUrl"], open_timeout=0.8, close_timeout=0.8) as ws:
                await ws.send(json.dumps({
                    "id": 888,
                    "method": "Runtime.evaluate",
                    "params": {"expression": "Boolean(document.querySelector('button[aria-label=\"Stop recording\"]'))"}
                }))
                deadline = time.monotonic() + 1.5
                while time.monotonic() < deadline:
                    remaining = max(0.05, deadline - time.monotonic())
                    msg = json.loads(await asyncio.wait_for(ws.recv(), timeout=min(0.8, remaining)))
                    if msg.get("id") == 888:
                        return bool(msg.get("result", {}).get("result", {}).get("value"))
                return None

        return asyncio.run(_check())
    except Exception:
        return None

def send_ctrl_m():
    controller = keyboard.Controller()
    time.sleep(0.04)
    controller.press(keyboard.Key.ctrl_l)
    time.sleep(0.03)
    controller.press('m')
    time.sleep(0.03)
    controller.release('m')
    time.sleep(0.03)
    controller.release(keyboard.Key.ctrl_l)

def send_enter():
    controller = keyboard.Controller()
    time.sleep(0.05)
    controller.press(keyboard.Key.enter)
    time.sleep(0.05)
    controller.release(keyboard.Key.enter)

def stop_all_speech():
    for pat in (
        "paplay.*antigravity_response",
        "paplay.*chatgpt_response",
        "paplay.*opencode_response",
        "paplay.*wa_msg",
        "ffplay.*opencode_response",
        "ffplay.*antigravity_response",
        "ffplay.*chatgpt_response",
        "tars_player.py",
    ):
        try:
            subprocess.run(["pkill", "-9", "-f", pat], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=2)
        except Exception:
            pass
    try:
        if os.path.exists(SPEAKING_LOCK):
            os.remove(SPEAKING_LOCK)
    except Exception:
        pass

def trigger_killswitch():
    stop_all_speech()
    if os.path.exists(DICTATING_LOCK):
        try:
            os.remove(DICTATING_LOCK)
        except Exception:
            pass
        send_ctrl_m()
    if os.path.exists(CHATGPT_DICTATING_LOCK):
        try:
            os.remove(CHATGPT_DICTATING_LOCK)
        except Exception:
            pass
        subprocess.run(["pkill", "-9", "-f", "arecord.*chatgpt_voice.wav"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    if os.path.exists(OPENCODE_DICTATING_LOCK):
        try:
            os.remove(OPENCODE_DICTATING_LOCK)
        except Exception:
            pass
        subprocess.run(["pkill", "-9", "-f", "arecord.*opencode_voice.wav"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    if os.path.exists(FREEFALL_DICTATING_LOCK):
        try:
            os.remove(FREEFALL_DICTATING_LOCK)
        except Exception:
            pass
        subprocess.run(["pkill", "-9", "-f", "arecord.*freefall_voice.wav"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    _stop_active_agy()
    subprocess.run(["pkill", "-f", "freefall.*run"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    set_mode("off")
    play_sound(CANCEL_TONE)


def _stop_active_agy():
    global _active_agy_proc
    with _active_agy_lock:
        proc = _active_agy_proc
        _active_agy_proc = None
    if proc is not None and proc.poll() is None:
        try:
            proc.terminate()
            try:
                proc.wait(timeout=1.0)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait(timeout=1.0)
        except Exception:
            pass


def is_freefall_drive_enabled():
    try:
        if not os.path.exists(FREEFALL_CONSENT_FILE):
            return False
        with open(FREEFALL_CONSENT_FILE, "r", encoding="utf-8") as f:
            data = json.load(f)
        return isinstance(data, dict) and data.get("drive_enabled") is True
    except Exception:
        return False


def _load_gemini_key():
    env_path = os.path.expanduser("~/.config/freefall/env")
    if os.environ.get("GEMINI_API_KEY"):
        return os.environ["GEMINI_API_KEY"].strip()
    try:
        with open(env_path, "r", encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if line.startswith("GEMINI_API_KEY="):
                    return line.split("=", 1)[1].strip()
    except Exception:
        pass
    return ""


def _transcribe_gemini(wav_path):
    import base64
    import urllib.request

    api_key = _load_gemini_key()
    if not api_key or not os.path.exists(wav_path):
        return ""
    with open(wav_path, "rb") as f:
        audio_b64 = base64.b64encode(f.read()).decode("ascii")
    payload = {
        "contents": [
            {
                "role": "user",
                "parts": [
                    {
                        "text": "Transcribe exactamente lo que se dice en espanol. Devuelve solo la transcripcion, sin comillas ni explicaciones."
                    },
                    {
                        "inline_data": {
                            "mime_type": "audio/wav",
                            "data": audio_b64,
                        }
                    },
                ],
            }
        ],
        "generationConfig": {"temperature": 0.0},
    }
    url = f"https://generativelanguage.googleapis.com/v1beta/models/gemini-3.5-transcribe:generateContent?key={api_key}"
    req = urllib.request.Request(
        url,
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json"},
    )
    with urllib.request.urlopen(req, timeout=15) as resp:
        data = json.loads(resp.read().decode("utf-8"))
    parts = (
        (data.get("candidates") or [{}])[0]
        .get("content", {})
        .get("parts") or []
    )
    return " ".join(p.get("text", "") for p in parts if isinstance(p, dict)).strip()


def _speak_tars(text):
    clean = (text or "").strip()
    if not clean:
        return
    try:
        if os.path.exists(STATE_FILE):
            with open(STATE_FILE, "r", encoding="utf-8") as f:
                sdata = json.load(f)
            if isinstance(sdata, dict) and (
                sdata.get("pc_audio_muted") is True
                or sdata.get("mute_pc_audio") is True
                or int(sdata.get("pc_voice_volume", 100)) <= 0
            ):
                return
    except Exception:
        pass
    try:
        wav_file = ruta_runtime("freefall_tts_reply.wav")
        from tars_voice_engine import synthesize_speech

        synthesize_speech(clean, wav_file)
        if os.path.exists(wav_file):
            _spawn_reaped(
                [python_tts(), recurso_tars("tars_player.py"), wav_file],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                start_new_session=True,
            )
    except Exception as exc:
        print(f"[TARS FreeFall] Error TTS: {exc}", flush=True)


def _run_agy_helium(user_text, live=False):
    global _active_agy_proc
    _stop_active_agy()
    if live:
        mode_note = (
            "FreeFall Drive esta ACTIVADO. Si la orden requiere ver o controlar la pantalla, "
            "usa freefall_observe, freefall_set_mode(mode='drive') y freefall_act de forma directa y rapida."
        )
    else:
        mode_note = (
            "FreeFall esta en modo seguro dry-run (no muevas mouse ni teclado real). "
            "Puedes observar la pantalla con freefall_observe si hace falta."
        )
    prompt = (
        f"{mode_note} "
        "Responde en espanol en UNA sola frase corta y clara sin markdown ni emojis "
        "confirmando lo que hiciste o si algo falto.\n\n"
        f"Orden del usuario: {user_text}"
    )
    cmd = [
        AGY_BIN,
        "--model",
        AGY_MODEL,
        "--mode",
        "auto",
        "--disable-slash-commands",
        "--output-format",
        "text",
        f"-p={prompt}",
    ]
    env = os.environ.copy()
    env.setdefault("DISPLAY", ":0")
    local_bin = os.path.expanduser("~/.local/bin")
    cur_path = env.get("PATH", "/usr/local/bin:/usr/bin:/bin")
    if local_bin not in cur_path.split(":"):
        env["PATH"] = f"{local_bin}:{cur_path}"
    proc = subprocess.Popen(
        cmd,
        env=env,
        cwd=os.path.expanduser("~"),
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    with _active_agy_lock:
        _active_agy_proc = proc
    try:
        out, err = proc.communicate(timeout=90)
        return proc.returncode, (out or "").strip(), (err or "").strip()
    except subprocess.TimeoutExpired:
        try:
            proc.kill()
            proc.communicate(timeout=2)
        except Exception:
            pass
        return -1, "", "timeout"
    finally:
        with _active_agy_lock:
            if _active_agy_proc is proc:
                _active_agy_proc = None


def process_freefall_voice(wav_path):
    try:
        text = ""
        try:
            text = _transcribe_gemini(wav_path)
        except Exception:
            text = ""
        if not text:
            subprocess.run(
                ["notify-send", "TARS (Helium Low)", "No se escucho ninguna orden", "-t", "2000"],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                check=False,
            )
            _speak_tars("No escuche ninguna orden.")
            return
        live = is_freefall_drive_enabled()
        title = "TARS Helium (Drive)" if live else "TARS Helium (Dry-Run)"
        subprocess.run(
            ["notify-send", title, text, "-t", "2500"],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            check=False,
        )
        rc, reply, err_txt = _run_agy_helium(text, live=live)
        print(f"[TARS Helium] rc={rc} reply={reply[:120]!r} err={err_txt[:200]!r}", flush=True)
        if reply:
            clean_reply = " ".join(reply.replace("*", "").replace("`", "").split())[:320]
            _speak_tars(clean_reply)
        elif "auto-denied" in err_txt.lower() or "permission" in err_txt.lower():
            _speak_tars("No tuve permiso para controlar la pantalla.")
        elif rc == 0 and not err_txt:
            _speak_tars("Ya hice tu tarea.")
        else:
            _speak_tars("Hubo un error al ejecutar la orden.")
    except Exception:
        _speak_tars("Hubo un error al ejecutar la orden.")


def start_freefall_ptt():
    global _ff_ptt_active
    with _ff_ptt_lock:
        if _ff_ptt_active:
            return
        _ff_ptt_active = True
    stop_all_speech()
    try:
        with open(FREEFALL_DICTATING_LOCK, "w") as f:
            f.write("1")
    except Exception:
        pass
    play_sound(CHIME_FILE, fallback=RECORD_START_TONE)
    subprocess.run(
        ["notify-send", "TARS (Helium Low)", "Escuchando... (suelta Ctrl+Espacio para enviar)", "-t", "1800"],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        check=False,
    )
    _spawn_reaped(
        ["arecord", "-D", "default", "-r", "16000", "-c", "1", "-f", "S16_LE", FREEFALL_VOICE_WAV],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )


def stop_freefall_ptt():
    global _ff_ptt_active
    with _ff_ptt_lock:
        if not _ff_ptt_active:
            return
        _ff_ptt_active = False
    try:
        if os.path.exists(FREEFALL_DICTATING_LOCK):
            os.remove(FREEFALL_DICTATING_LOCK)
    except Exception:
        pass
    play_sound(RECORD_END_TONE)
    subprocess.run(["pkill", "-INT", "-f", "arecord.*freefall_voice.wav"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    time.sleep(0.05)
    threading.Thread(target=process_freefall_voice, args=(FREEFALL_VOICE_WAV,), daemon=True).start()

def process_chatgpt_transcription(wav_path=None):
    wav = wav_path or CHATGPT_VOICE_WAV
    try:
        script = """
import whisper, sys
try:
    model = whisper.load_model("tiny")
    res = model.transcribe(sys.argv[1], language="es", fp16=False)
    text = res.get("text", "").strip()
    if text:
        sys.stdout.write(text)
except Exception:
    pass
"""
        out = subprocess.check_output([PYTHON_WHISPER, "-c", script, wav], text=True, timeout=60).strip()
        if out:
            controller = keyboard.Controller()
            time.sleep(0.05)
            controller.type(out)
            time.sleep(0.1)
            send_enter()
    except Exception:
        pass

def trigger_single_action():
    stop_all_speech()
    current_mode = get_mode()
    
    if current_mode == "off":
        return

    active_win = get_active_window()
    is_chatgpt = "chatgpt" in active_win or "codex" in active_win
    is_opencode = "opencode" in active_win

    if is_opencode:
        # Modo dictado para OpenCode (TUI o app, ventana enfocada)
        if os.path.exists(OPENCODE_DICTATING_LOCK):
            try:
                os.remove(OPENCODE_DICTATING_LOCK)
            except Exception:
                pass
            play_sound(RECORD_END_TONE)
            subprocess.run(["pkill", "-INT", "-f", "arecord.*opencode_voice.wav"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            time.sleep(0.05)
            threading.Thread(target=process_chatgpt_transcription, args=(OPENCODE_VOICE_WAV,), daemon=True).start()
        else:
            with open(OPENCODE_DICTATING_LOCK, "w") as f:
                f.write("1")
            play_sound(RECORD_START_TONE)
            _spawn_reaped(["arecord", "-D", "default", "-r", "16000", "-c", "1", "-f", "S16_LE", OPENCODE_VOICE_WAV],
                          stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    elif is_chatgpt:
        # Modo dictado inteligente para ChatGPT
        if os.path.exists(CHATGPT_DICTATING_LOCK):
            try:
                os.remove(CHATGPT_DICTATING_LOCK)
            except Exception:
                pass
            play_sound(RECORD_END_TONE)
            subprocess.run(["pkill", "-INT", "-f", "arecord.*chatgpt_voice.wav"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            time.sleep(0.05)
            threading.Thread(target=process_chatgpt_transcription, daemon=True).start()
        else:
            with open(CHATGPT_DICTATING_LOCK, "w") as f:
                f.write("1")
            play_sound(RECORD_START_TONE)
            _spawn_reaped(["arecord", "-D", "default", "-r", "16000", "-c", "1", "-f", "S16_LE", CHATGPT_VOICE_WAV],
                          stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    else:
        # Modo nativo para Antigravity: verificar estado real en el DOM
        actual_rec = is_antigravity_actually_recording()
        if actual_rec is not None:
            is_recording = actual_rec
        else:
            is_recording = os.path.exists(DICTATING_LOCK)

        if is_recording:
            try:
                if os.path.exists(DICTATING_LOCK):
                    os.remove(DICTATING_LOCK)
            except Exception:
                pass
            play_sound(RECORD_END_TONE)
            send_ctrl_m()
            time.sleep(0.15)
            send_enter()
        else:
            with open(DICTATING_LOCK, "w") as f:
                f.write("1")
            play_sound(RECORD_START_TONE)
            send_ctrl_m()

def on_press(key):
    if key in (keyboard.Key.ctrl, keyboard.Key.ctrl_l, keyboard.Key.ctrl_r):
        _ctrl_held.add(key)
        return
    if key == keyboard.Key.space and _ctrl_held:
        threading.Thread(target=start_freefall_ptt, daemon=True).start()
        return

    if not is_target_key(key):
        return

    now = time.time()
    with tap_lock:
        tap_times.append(now)
        while tap_times and now - tap_times[0] > 1.2:
            tap_times.pop(0)

        if len(tap_times) >= 3:
            tap_times.clear()
            trigger_killswitch()
            return

    trigger_single_action()


def monitor_bluetooth_headsets():
    import glob, select, evdev
    while True:
        matched_devices = []
        try:
            for ev_path in glob.glob("/dev/input/event*"):
                dev = None
                try:
                    dev = evdev.InputDevice(ev_path)
                    name_lower = dev.name.lower()
                    if "avrcp" in name_lower or "headset" in name_lower or "gd28" in name_lower:
                        matched_devices.append(dev)
                    else:
                        dev.close()
                except Exception:
                    if dev is not None:
                        try:
                            dev.close()
                        except Exception:
                            pass
                    continue

            if not matched_devices:
                time.sleep(3)
                continue

            dev_map = {d.fd: d for d in matched_devices}
            should_rescan = False
            while not should_rescan:
                r, _, _ = select.select(list(dev_map.keys()), [], [], 2.5)
                # Verificar si cambio la lista de dispositivos
                current_paths = set(glob.glob("/dev/input/event*"))
                if set(d.path for d in matched_devices) != (current_paths & set(d.path for d in matched_devices)):
                    break

                for fd in r:
                    dev = dev_map.get(fd)
                    if not dev:
                        continue
                    try:
                        for ev in dev.read():
                            if ev.type == evdev.ecodes.EV_KEY and ev.value == 1:
                                # Teclas tipicas de auricular bluetooth (Play, Pause, Voice Command, Hook, Next)
                                key_name = evdev.ecodes.KEY.get(ev.code, "")
                                if isinstance(key_name, list):
                                    key_name = key_name[0]
                                if any(k in key_name for k in ["PLAY", "PAUSE", "VOICE", "HOOK", "MEDIA", "MIC"]):
                                    now = time.time()
                                    with tap_lock:
                                        tap_times.append(now)
                                        while tap_times and now - tap_times[0] > 1.2:
                                            tap_times.pop(0)
                                        if len(tap_times) >= 3:
                                            tap_times.clear()
                                            trigger_killswitch()
                                            continue
                                    trigger_single_action()
                    except Exception:
                        should_rescan = True
                        break
        except Exception:
            time.sleep(3)
        finally:
            for dev in matched_devices:
                try:
                    dev.close()
                except Exception:
                    pass

def on_release(key):
    if key in (keyboard.Key.ctrl, keyboard.Key.ctrl_l, keyboard.Key.ctrl_r):
        _ctrl_held.discard(key)
        if not _ctrl_held and _ff_ptt_active:
            threading.Thread(target=stop_freefall_ptt, daemon=True).start()
    elif key == keyboard.Key.space and _ff_ptt_active:
        threading.Thread(target=stop_freefall_ptt, daemon=True).start()


def main():
    threading.Thread(target=monitor_bluetooth_headsets, daemon=True).start()
    for lock in [DICTATING_LOCK, CHATGPT_DICTATING_LOCK, OPENCODE_DICTATING_LOCK, FREEFALL_DICTATING_LOCK]:
        if os.path.exists(lock):
            try:
                os.remove(lock)
            except Exception:
                pass
    with keyboard.Listener(on_press=on_press, on_release=on_release) as listener:
        listener.join()

if __name__ == "__main__":
    main()
