#!/usr/bin/env python3
import re
import os
import sys
import json
import uuid
import time
import ssl
import socket
import wave
import hashlib
import mimetypes
import shutil
import subprocess
import asyncio
import threading
import urllib.parse
import urllib.request
from websockets.sync.client import connect
from aiohttp import web
import edge_tts


def generate_qr_data_url(data_str):
    if not data_str:
        return ""
    try:
        import qrcode, io, base64
        qr = qrcode.QRCode(box_size=6, border=2)
        qr.add_data(data_str)
        qr.make(fit=True)
        img = qr.make_image(fill_color="#0f172a", back_color="#ffffff")
        buf = io.BytesIO()
        img.save(buf, format="PNG")
        b64 = base64.b64encode(buf.getvalue()).decode("ascii")
        return f"data:image/png;base64,{b64}"
    except Exception as e:
        print(f"[TARS Web] Error generando QR data URL: {e}")
        return ""
try:
    from email.utils import parsedate_to_datetime as _parsedate_to_datetime
    from datetime import timezone as _tz
    from edge_tts import constants as _etts_const, communicate as _etts_comm, drm as _etts_drm
    import aiohttp as _aiohttp
    _NEW_WSS_URL = (
        "wss://api.msedgeservices.com/tts/cognitiveservices/websocket/v1"
        f"?Ocp-Apim-Subscription-Key={_etts_const.TRUSTED_CLIENT_TOKEN}"
    )
    _etts_const.WSS_URL = _NEW_WSS_URL
    _etts_comm.WSS_URL = _NEW_WSS_URL
    def _safe_parse_rfc2616_date(date_str):
        try:
            p = _parsedate_to_datetime(date_str)
            return (p.replace(tzinfo=_tz.utc) if p.tzinfo is None else p).timestamp()
        except Exception:
            return None
    _etts_drm.DRM.parse_rfc2616_date = staticmethod(_safe_parse_rfc2616_date)

    async def _patched_stream(self):
        if self.state["stream_was_called"]:
            raise RuntimeError("stream can only be called once.")
        self.state["stream_was_called"] = True

        for self.state["partial_text"] in self.texts:
            self.state["chunk_audio_bytes"] = 0
            try:
                async for message in self._Communicate__stream():
                    yield message
            except _aiohttp.ClientResponseError as e:
                if e.status not in (403, 429):
                    raise
                _etts_drm.DRM.handle_client_response_error(e)
                self.state["chunk_audio_bytes"] = 0
                async for message in self._Communicate__stream():
                    yield message

    _etts_comm.Communicate.stream = _patched_stream
except Exception as _e:
    print(f"[TARS Web] Warning aplicando patch edge_tts: {_e}")
import vosk

import hmac
import ipaddress
import secrets
import tempfile
from pathlib import Path
from urllib.parse import quote as _url_quote

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
if BASE_DIR not in sys.path:
    sys.path.insert(0, BASE_DIR)

try:
    from integraciones import (
        procesar_intencion_luces,
        ControlLucesTuya,
        procesar_intencion_heladera,
        AmigosHeladera
    )
except Exception as _e:
    procesar_intencion_luces = lambda t: None
    procesar_intencion_heladera = lambda t: None
    ControlLucesTuya = None
    AmigosHeladera = None

try:
    from tars_voice_bridge import PipeWireVoiceBridge
except Exception as _e:
    print(f"[TARS Web] Warning importando tars_voice_bridge: {_e}")
    PipeWireVoiceBridge = None

WEB_DIR = os.path.join(BASE_DIR, "web")
STATIC_DIR = os.path.join(WEB_DIR, "static")
MEDIA_DIR = os.path.join(WEB_DIR, "media")
CERTS_DIR = os.path.join(BASE_DIR, "certs")
CERT_FILE = os.path.join(CERTS_DIR, "cert.pem")
KEY_FILE = os.path.join(CERTS_DIR, "key.pem")

USER_HOME = os.path.expanduser("~")
DEFAULT_CONFIG_DIR = os.environ.get("TARS_CONFIG_DIR") or (
    os.path.join(USER_HOME, ".gemini", "config")
    if os.path.exists(os.path.join(USER_HOME, ".gemini", "config"))
    else os.path.join(USER_HOME, ".config", "tars")
)
os.makedirs(DEFAULT_CONFIG_DIR, exist_ok=True)

VOSK_CANDIDATES = [
    os.path.join(USER_HOME, ".gemini", "models", "vosk-model-small-es-0.42"),
    os.path.join(USER_HOME, ".config", "tars", "models", "vosk-model-small-es-0.42"),
    os.path.join(BASE_DIR, "models", "vosk-model-small-es-0.42"),
]
VOSK_MODEL_PATH = os.environ.get("VOSK_MODEL_PATH") or next((p for p in VOSK_CANDIDATES if os.path.exists(p)), VOSK_CANDIDATES[0])
TTS_VOICE = os.environ.get("TARS_VOICE", "es-AR-ElenaNeural")

os.makedirs(MEDIA_DIR, exist_ok=True)

# --- Seguridad: token Bearer persistente, SSL verificado y validacion de rutas/hosts ---
AUTH_TOKEN_FILE = os.path.join(DEFAULT_CONFIG_DIR, "tars_auth_token")
MAX_UPLOAD_BYTES = int(os.environ.get("TARS_MAX_UPLOAD_BYTES", str(20 * 1024 * 1024)))
_CACHED_AUTH_TOKEN = None


def _write_secret_file(filepath, content):
    os.makedirs(os.path.dirname(filepath), exist_ok=True)
    tmp_path = f"{filepath}.{os.getpid()}.{threading.get_ident()}.tmp"
    fd = os.open(tmp_path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(content)
    except Exception:
        try:
            os.close(fd)
        except OSError:
            pass
        try:
            if os.path.exists(tmp_path):
                os.remove(tmp_path)
        except OSError:
            pass
        raise
    try:
        os.chmod(tmp_path, 0o600)
    except OSError:
        pass
    os.replace(tmp_path, filepath)


def _write_json_atomic(filepath, data, mode=0o600, indent=None, trailing_newline=False):
    os.makedirs(os.path.dirname(filepath), exist_ok=True)
    tmp_path = f"{filepath}.{os.getpid()}.{threading.get_ident()}.tmp"
    fd = os.open(tmp_path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, mode)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump(data, fh, indent=indent)
            if trailing_newline:
                fh.write("\n")
    except Exception:
        try:
            os.close(fd)
        except OSError:
            pass
        try:
            if os.path.exists(tmp_path):
                os.remove(tmp_path)
        except OSError:
            pass
        raise
    try:
        os.chmod(tmp_path, mode)
    except OSError:
        pass
    os.replace(tmp_path, filepath)


def get_auth_token():
    global _CACHED_AUTH_TOKEN
    if _CACHED_AUTH_TOKEN:
        return _CACHED_AUTH_TOKEN
    env_tok = os.environ.get("TARS_AUTH_TOKEN", "").strip()
    if env_tok:
        _CACHED_AUTH_TOKEN = env_tok
        return _CACHED_AUTH_TOKEN
    if os.path.exists(AUTH_TOKEN_FILE):
        try:
            with open(AUTH_TOKEN_FILE, "r", encoding="utf-8") as fh:
                tok = fh.read().strip()
            if len(tok) >= 24:
                _CACHED_AUTH_TOKEN = tok
                return _CACHED_AUTH_TOKEN
        except Exception:
            pass
    tok = secrets.token_urlsafe(32)
    _write_secret_file(AUTH_TOKEN_FILE, tok + "\n")
    _CACHED_AUTH_TOKEN = tok
    return _CACHED_AUTH_TOKEN


def is_request_authenticated(request):
    expected = get_auth_token()
    auth_hdr = request.headers.get("Authorization", "")
    candidate = ""
    if auth_hdr.lower().startswith("bearer "):
        candidate = auth_hdr[7:].strip()
    if not candidate:
        candidate = request.headers.get("X-TARS-Token", "").strip()
    if not candidate:
        candidate = request.cookies.get("tars_token", "").strip()
    if not candidate:
        candidate = request.query.get("token", "").strip()
    return bool(candidate) and hmac.compare_digest(candidate, expected)


def _create_verified_ssl_context():
    ca_bundle = os.environ.get("TARS_CA_BUNDLE", "").strip()
    if ca_bundle and os.path.isfile(ca_bundle):
        ctx = ssl.create_default_context(cafile=ca_bundle)
    else:
        ctx = ssl.create_default_context()
    ctx.minimum_version = ssl.TLSVersion.TLSv1_2
    return ctx


def get_cert_sha256_fingerprint(cert_path=None):
    target = cert_path or CERT_FILE
    try:
        if not target or not os.path.isfile(target):
            return ""
        with open(target, "r", encoding="utf-8") as fh:
            pem_data = fh.read()
        der_bytes = ssl.PEM_cert_to_DER_cert(pem_data)
        return hashlib.sha256(der_bytes).hexdigest().lower()
    except Exception:
        return ""


def _build_qr_query(token, cert_fp=""):
    params = []
    if token:
        params.append(f"token={token}")
    if cert_fp:
        params.append(f"fp={cert_fp}")
    return ("/?" + "&".join(params)) if params else "" 


def _is_allowed_remote_host(host_str):
    host = str(host_str or "").strip().lower()
    if not host or any(c in host for c in " /\\@:?#\r\n"):
        return False
    if host.endswith(".ts.net") and re.fullmatch(r"[a-z0-9.-]+\.ts\.net", host):
        return True
    try:
        ip_obj = ipaddress.ip_address(host)
        if ip_obj.is_loopback or ip_obj.is_link_local or ip_obj.is_multicast:
            return False
        ts_net = ipaddress.ip_network("100.64.0.0/10")
        if ip_obj in ts_net:
            return True
        if ip_obj.is_private and os.environ.get("TARS_ALLOW_LAN_PROXY", "0") == "1":
            return True
    except ValueError:
        pass
    return False


def _sanitize_download_filename(name):
    base = os.path.basename(str(name or "archivo")).replace("\r", "").replace("\n", "")
    clean = re.sub(r'[^\w.\- ()]', "_", base).strip(" .")
    return clean or "archivo"


def _get_allowed_download_roots():
    roots = [Path(MEDIA_DIR).resolve()]
    if "UPLOADS_DIR" in globals():
        roots.append(Path(UPLOADS_DIR).resolve())
    extra = os.environ.get("TARS_ALLOWED_DOWNLOAD_DIRS", "").strip()
    for entry in extra.split(":"):
        entry = entry.strip()
        if entry and os.path.isdir(entry):
            roots.append(Path(entry).resolve())
    return roots


_CONVO_IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".gif", ".webp", ".bmp", ".avif"}
_CONVO_VIDEO_EXTS = {".mp4", ".webm", ".mov", ".mkv", ".m4v", ".ogv"}
_CONVO_AUDIO_EXTS = {".wav", ".mp3", ".ogg", ".m4a", ".flac", ".aac", ".opus"}
_ALLOWED_CONVO_MEDIA_EXTS = _CONVO_IMAGE_EXTS | _CONVO_VIDEO_EXTS | _CONVO_AUDIO_EXTS
_SENSITIVE_FILENAME_PATTERNS = (
    ".env", "tars_auth_token", "id_rsa", "id_ed25519", "authorized_keys", "shadow", "passwd"
)
_SENSITIVE_SUFFIXES = {".key", ".pem", ".p12", ".pfx", ".keystore", ".jks", ".kdbx"}
_REFERENCED_CONVO_MEDIA_LOCK = threading.Lock()
_REFERENCED_CONVO_MEDIA_PATHS = {}
_REFERENCED_CONVO_SCAN_TS = 0.0
_MAX_REFERENCED_MEDIA_ENTRIES = 2000


def _is_sensitive_download_path(resolved: Path) -> bool:
    try:
        resolved_str = str(resolved)
        parts = [p.lower() for p in resolved.parts]
        blocked_top = {"/etc", "/proc", "/sys", "/dev", "/root"}
        for b in blocked_top:
            if resolved_str == b or resolved_str.startswith(b + "/"):
                return True
        home = Path.home().resolve()
        for rel_dir in (".ssh", ".gnupg", ".aws", ".kube"):
            sec_dir = (home / rel_dir).resolve()
            if resolved == sec_dir or sec_dir in resolved.parents:
                return True
        name_low = resolved.name.lower()
        if resolved.suffix.lower() in _SENSITIVE_SUFFIXES:
            return True
        if any(pat in name_low for pat in _SENSITIVE_FILENAME_PATTERNS):
            return True
        if ".system_generated" in parts:
            return True
    except Exception:
        return True
    return False


def _register_referenced_media_path(raw_path: str) -> str:
    if not raw_path or not isinstance(raw_path, str):
        return ""
    clean_p = raw_path.split("#")[0].strip()
    if clean_p.startswith("file://"):
        clean_p = clean_p.replace("file://", "", 1)
    if not clean_p or "\x00" in clean_p or not os.path.isabs(clean_p):
        return ""
    if ".." in Path(clean_p).parts:
        return ""
    try:
        resolved = Path(clean_p).resolve(strict=True)
    except OSError:
        return ""
    if not resolved.is_file():
        return ""
    if resolved.suffix.lower() not in _ALLOWED_CONVO_MEDIA_EXTS:
        return ""
    if _is_sensitive_download_path(resolved):
        return ""
    key = str(resolved)
    now = time.time()
    with _REFERENCED_CONVO_MEDIA_LOCK:
        _REFERENCED_CONVO_MEDIA_PATHS[key] = now
        if len(_REFERENCED_CONVO_MEDIA_PATHS) > _MAX_REFERENCED_MEDIA_ENTRIES:
            oldest = sorted(_REFERENCED_CONVO_MEDIA_PATHS.items(), key=lambda kv: kv[1])
            for old_k, _ in oldest[: len(oldest) - _MAX_REFERENCED_MEDIA_ENTRIES]:
                _REFERENCED_CONVO_MEDIA_PATHS.pop(old_k, None)
    return key


def _extract_media_paths_from_text(text: str):
    if not text or not isinstance(text, str):
        return []
    import urllib.parse as _up
    found = []
    for m in re.findall(r'file://(/[^\)\s#"<>`]+)', text):
        found.append(_up.unquote(m).split("#")[0].strip())
    for m in re.findall(r'((?:/home|/tmp|/var|/opt|/mnt|/media)/[\w\-./ %]+?\.[a-zA-Z0-9]{2,5})(?=[\s\)"\'`<>\],;]|$)', text):
        found.append(_up.unquote(m).strip())
    return found


def _refresh_active_convo_referenced_media(force: bool = False):
    global _REFERENCED_CONVO_SCAN_TS
    now = time.monotonic()
    min_interval = 2.0 if force else 15.0
    if now - _REFERENCED_CONVO_SCAN_TS < min_interval:
        return
    _REFERENCED_CONVO_SCAN_TS = now

    brain_dir = os.path.expanduser("~/.gemini/antigravity/brain")
    if not os.path.isdir(brain_dir):
        return

    candidates = []
    try:
        pinned_ids = _read_pinned_chats_cache() if "_read_pinned_chats_cache" in globals() else set()
        for convo_id in os.listdir(brain_dir):
            if convo_id.startswith(".") or convo_id == "tempmediaStorage" or len(convo_id) < 20:
                continue
            t_path = os.path.join(brain_dir, convo_id, ".system_generated", "logs", "transcript.jsonl")
            if os.path.isfile(t_path):
                try:
                    mtime = os.path.getmtime(t_path)
                    candidates.append((1 if convo_id in pinned_ids else 0, mtime, t_path))
                except OSError:
                    continue
        candidates.sort(key=lambda item: (item[0], item[1]), reverse=True)
        for _, _, t_path in candidates[:25]:
            try:
                with open(t_path, "rb") as f:
                    f.seek(0, os.SEEK_END)
                    size = f.tell()
                    read_size = min(size, 1048576)
                    f.seek(size - read_size)
                    chunk = f.read(read_size).decode("utf-8", errors="ignore")
                for p in _extract_media_paths_from_text(chunk):
                    _register_referenced_media_path(p)
            except Exception:
                continue
    except Exception:
        pass


def _is_allowed_antigravity_media(resolved: Path) -> bool:
    if not resolved.is_file():
        return False
    if resolved.suffix.lower() not in _ALLOWED_CONVO_MEDIA_EXTS:
        return False
    if _is_sensitive_download_path(resolved):
        return False

    key = str(resolved)
    with _REFERENCED_CONVO_MEDIA_LOCK:
        if key in _REFERENCED_CONVO_MEDIA_PATHS:
            return True

    # Permitir archivos multimedia dentro de ~/.gemini/antigravity/brain/<convo_id>/
    brain_root = Path(os.path.expanduser("~/.gemini/antigravity/brain")).resolve()
    try:
        if brain_root in resolved.parents:
            rel = resolved.relative_to(brain_root)
            if len(rel.parts) >= 2 and len(rel.parts[0]) >= 20 and not rel.parts[0].startswith("."):
                _register_referenced_media_path(key)
                return True
    except Exception:
        pass

    _refresh_active_convo_referenced_media(force=True)
    with _REFERENCED_CONVO_MEDIA_LOCK:
        return key in _REFERENCED_CONVO_MEDIA_PATHS

vosk.SetLogLevel(-1)
vosk_model = None
if os.path.exists(VOSK_MODEL_PATH):
    try:
        vosk_model = vosk.Model(VOSK_MODEL_PATH)
        print("[TARS Web] Modelo Vosk cargado exitosamente.")
    except Exception as e:
        print(f"[TARS Web] Error cargando Vosk: {e}")

def clean_latex_math(math_str):
    # Fracciones: \frac{a}{b} -> a sobre b
    math_str = re.sub(r"\\frac\{([^{}]+)\}\{([^{}]+)\}", r" \1 sobre \2 ", math_str)
    # Raices: \sqrt{x} -> raiz de x
    math_str = re.sub(r"\\sqrt\{([^{}]+)\}", r" raíz de \1 ", math_str)
    # Modulo o valor absoluto |x|
    math_str = re.sub(r"\|([^|]+)\|", r" módulo de \1 ", math_str)
    # Operadores y comparadores
    math_str = re.sub(r"\\(?:approx)\b", " aproximadamente ", math_str)
    math_str = re.sub(r"\\(?:neq|ne)\b", " distinto de ", math_str)
    math_str = re.sub(r"\\(?:leq|le)\b", " menor o igual a ", math_str)
    math_str = re.sub(r"\\(?:geq|ge)\b", " mayor o igual a ", math_str)
    math_str = re.sub(r"\\times\b", " por ", math_str)
    math_str = re.sub(r"\\pm\b", " más o menos ", math_str)
    math_str = re.sub(r"\\cdot\b", " por ", math_str)
    math_str = re.sub(r"\\in\b", " en ", math_str)
    math_str = re.sub(r"\\max\b", " máximo ", math_str)
    math_str = re.sub(r"\\min\b", " mínimo ", math_str)
    math_str = re.sub(r"\\sum\b", " suma ", math_str)
    math_str = re.sub(r"\\int\b", " integral ", math_str)
    # Letras griegas
    math_str = re.sub(r"\\alpha\b", " alfa ", math_str)
    math_str = re.sub(r"\\beta\b", " beta ", math_str)
    math_str = re.sub(r"\\gamma\b", " gamma ", math_str)
    math_str = re.sub(r"\\delta\b", " delta ", math_str)
    math_str = re.sub(r"\\theta\b", " tita ", math_str)
    math_str = re.sub(r"\\mu\b", " micro ", math_str)
    math_str = re.sub(r"\\pi\b", " pi ", math_str)
    math_str = re.sub(r"\\sigma\b", " sigma ", math_str)
    math_str = re.sub(r"\\tau\b", " tau ", math_str)
    math_str = re.sub(r"\\omega\b", " omega ", math_str)
    # Envolturas comunes: \text{...}, \mathbf{...}, \tilde{...}
    math_str = re.sub(r"\\(?:text|mathbf|mathit|mathrm|mathcal|tilde|hat|bar)\{([^{}]*)\}", r" \1 ", math_str)
    # Potencias
    math_str = re.sub(r"\^\{2\}|\^2", " al cuadrado ", math_str)
    math_str = re.sub(r"\^\{3\}|\^3", " al cubo ", math_str)
    math_str = re.sub(r"\^\{([^{}]*)\}", r" elevado a la \1 ", math_str)
    math_str = re.sub(r"\^([0-9a-zA-Z])", r" elevado a la \1 ", math_str)
    # Subindices
    math_str = re.sub(r"_\{([^{}]*)\}", r" sub \1 ", math_str)
    math_str = re.sub(r"_([0-9a-zA-Z])", r" sub \1 ", math_str)
    # Igualdad y signos
    math_str = re.sub(r"=", " es igual a ", math_str)
    math_str = re.sub(r"\+", " más ", math_str)
    # Limpieza de sintaxis residual
    math_str = re.sub(r"\\(?:left|right|big|Big)\b", "", math_str)
    math_str = re.sub(r"\\[a-zA-Z]+", " ", math_str)
    math_str = re.sub(r"[{}\[\]()]", " ", math_str)
    math_str = math_str.replace("_", " ")
    return " " + math_str + " "


def clean_text_for_speech(text):
    if not text:
        return ""
    # 1. Bloques de codigo multilínea
    text = re.sub(r"```[\s\S]*?```", " [código en pantalla] ", text)
    # 2. Bloques display de formulas ($$...$$ o \[...\])
    def replace_display_math(m):
        inner = m.group(1).strip()
        if len(inner) > 60:
            return " [fórmula en pantalla] "
        return clean_latex_math(inner)
    text = re.sub(r"\$\$([\s\S]*?)\$\$", replace_display_math, text)
    text = re.sub(r"\\\[([\s\S]*?)\\\]", replace_display_math, text)
    # 3. Formulas inline: $...$ o \(...\)
    text = re.sub(r"\$([^\$\n]+)\$", lambda m: clean_latex_math(m.group(1)), text)
    text = re.sub(r"\\\((.*?)\\\)", lambda m: clean_latex_math(m.group(1)), text)
    # 4. Links y URLs
    text = re.sub(r"!\[.*?\]\(.*?\)", "", text)
    text = re.sub(r"\[(.*?)\]\([^\)]+\)", r"\1", text)
    text = re.sub(r"https?://\S+", "", text)
    text = re.sub(r"file://\S+", "", text)

    # 5. Tratamiento fonético exhaustivo de BARRAS DIAGONALES (evitar 'barra diagonal')
    # 5.1 Fonemas o letras aisladas entre barras: /a/, /e/, /i/, /o/, /u/ -> vocal a, vocal e...
    text = re.sub(r"/([aeiouAEIOUÁÉÍÓÚ])/", r" vocal \1 ", text)
    # 5.2 Fonemas consonánticos o palabras entre barras: /pa/, /s/, /t/ -> pa, s, t
    text = re.sub(r"/([a-zA-ZáéíóúÁÉÍÓÚñÑ0-9]+)/", r" \1 ", text)
    # 5.3 Abreviaturas comunes con barra
    text = re.sub(r"\by/o\b", " y o ", text, flags=re.IGNORECASE)
    text = re.sub(r"\bc/u\b", " cada uno ", text, flags=re.IGNORECASE)
    text = re.sub(r"\bs/d\b", " sin datos ", text, flags=re.IGNORECASE)
    text = re.sub(r"\bn/a\b", " no aplica ", text, flags=re.IGNORECASE)
    # 5.4 Fechas numéricas: 28/08/2026 o 28/08
    text = re.sub(r"\b(\d{1,2})/(\d{1,2})/(\d{2,4})\b", r" \1 de \2 de \3 ", text)
    text = re.sub(r"\b(\d{1,2})/(\d{1,2})\b", r" \1 del \2 ", text)
    # 5.5 Unidades comunes con barra
    text = re.sub(r"\bkm/h\b", " kilómetros por hora ", text, flags=re.IGNORECASE)
    text = re.sub(r"\bm/s\b", " metros por segundo ", text, flags=re.IGNORECASE)
    text = re.sub(r"\bbits/s\b", " bits por segundo ", text, flags=re.IGNORECASE)
    text = re.sub(r"\bmuestras/s(?:eg)?\b", " muestras por segundo ", text, flags=re.IGNORECASE)
    # 5.6 Rutas de archivos y carpetas: separar niveles y conservar nombres limpios
    text = re.sub(r'([a-zA-Z0-9_.-]+)/([a-zA-Z0-9_.-]+\.[a-zA-Z0-9]+)', r'\1 \2', text)
    text = re.sub(r'/(?=[\w.-]+/)', ' ', text)
    # 5.7 Alternativas entre palabras (ej. PCA/UMAP -> PCA o UMAP)
    text = re.sub(r"([a-zA-ZáéíóúÁÉÍÓÚñÑ0-9]+)/([a-zA-ZáéíóúÁÉÍÓÚñÑ0-9]+)", r"\1 o \2", text)
    # 5.8 ELIMINACION TOTAL Y ABSOLUTA DE CUALQUIER BARRA DIAGONAL O INVERTIDA RESTANTE
    text = text.replace("/", " ")
    text = text.replace("\\", " ")

    # 6. Codigo inline entre backticks
    text = re.sub(r"`([^`]+)`", r"\1", text)
    # 7. Tags HTML
    text = re.sub(r"<[^>]+>", "", text)
    # 8. Unidades de ingenieria y bioelectricas
    text = re.sub(r"\bkHz\b", " kilohertz ", text)
    text = re.sub(r"\bHz\b", " hertz ", text)
    text = re.sub(r"\bms\b", " milisegundos ", text)
    text = re.sub(r"\bseg\b", " segundos ", text)
    text = re.sub(r"\b(\d+)\s*s\b", r"\1 segundos ", text)
    text = re.sub(r"\buV\b|\bµV\b", " microvoltios ", text)
    # 9. Listas numeradas y viñetas
    text = re.sub(r"^\s*[-*+]\s+", "", text, flags=re.MULTILINE)
    text = re.sub(r"^\s*\d+\.\s+", "", text, flags=re.MULTILINE)
    text = re.sub(r"^[#]+\s*", "", text, flags=re.MULTILINE)
    # 10. ELIMINACION DEFINITIVA DE SIMBOLOS PROBLEMÁTICOS PARA TTS
    text = text.replace("$", " ")
    text = text.replace("_", " ")  # Nunca mas Edge-TTS pronunciando "guión bajo"
    text = re.sub(r"[*#~`><|\\^]", " ", text)
    text = re.sub(r"[{}[\]]", " ", text)
    # 11. Normalizar puntuacion (sin romper numeros decimales como 1.25)
    text = re.sub(r"\s*,\s*", ", ", text)
    text = re.sub(r"(?<!\d)\s*\.\s*|\s*\.\s*(?!\d)", ". ", text)
    text = re.sub(r"\s+", " ", text).strip()
    return text


def extract_conversational_speech(text):
    clean = clean_text_for_speech(text)
    if not clean:
        return ""
    if len(clean) <= 320:
        return clean

    # Sintesis concisa de las primeras 2 oraciones para no cansar al oido
    sentences = re.split(r'(?<=[.!?])\s+', clean)
    summary = ""
    for s in sentences:
        s = s.strip()
        if not s:
            continue
        if len(summary) + len(s) < 300:
            summary = (summary + " " + s).strip()
        else:
            break

    if not summary:
        summary = clean[:250].rsplit(".", 1)[0] + "."

    if not summary.endswith(('.', '!', '?')):
        summary += "."

    return summary + " El detalle completo y código lo tenés en pantalla."


TTS_CACHE = {}
TTS_LOCK = None

async def generate_tts_file(text):
    global TTS_LOCK
    if TTS_LOCK is None:
        TTS_LOCK = asyncio.Lock()
    clean_text = extract_conversational_speech(text)
    if not clean_text:
        return None

    async with TTS_LOCK:
        cached_url = TTS_CACHE.get(clean_text)
        if cached_url:
            cached_path = os.path.join(MEDIA_DIR, os.path.basename(cached_url))
            if os.path.exists(cached_path):
                return cached_url

        filename = f"reply_{uuid.uuid4().hex[:8]}.mp3"
        filepath = os.path.join(MEDIA_DIR, filename)
        def _cache_tts_url(key, url_val):
            TTS_CACHE[key] = url_val
            if len(TTS_CACHE) > 200:
                for old_k in list(TTS_CACHE.keys())[: len(TTS_CACHE) - 200]:
                    TTS_CACHE.pop(old_k, None)

        try:
            comm = edge_tts.Communicate(clean_text, TTS_VOICE, rate="-4%")
            await comm.save(filepath)
            if os.path.exists(filepath) and os.path.getsize(filepath) > 0:
                url = f"/media/{filename}"
                _cache_tts_url(clean_text, url)
                return url
        except Exception as e:
            print(f"[TARS Web] Error en generacion de audio TTS (edge-tts): {e}, usando fallback...")
            try:
                def _gtts_fallback():
                    short_q = clean_text[:200]
                    g_url = f"https://translate.google.com/translate_tts?ie=UTF-8&tl=es&client=tw-ob&q={urllib.parse.quote(short_q)}"
                    req = urllib.request.Request(g_url, headers={"User-Agent": "Mozilla/5.0"})
                    with urllib.request.urlopen(req, timeout=4.0) as r:
                        with open(filepath, "wb") as f:
                            f.write(r.read())
                await asyncio.to_thread(_gtts_fallback)
                if os.path.exists(filepath) and os.path.getsize(filepath) > 0:
                    url = f"/media/{filename}"
                    _cache_tts_url(clean_text, url)
                    return url
            except Exception as e2:
                print(f"[TARS Web] Fallback TTS tambien fallo: {e2}")
                TTS_CACHE.pop(clean_text, None)
    return None

def transcribe_wav(wav_path):
    if not os.path.exists(wav_path):
        return ""
    # 1. Intentar primero reconocimiento de alta precision en español rioplatense (es-AR)
    try:
        import speech_recognition as sr
        recognizer = sr.Recognizer()
        with sr.AudioFile(wav_path) as source:
            audio_data = recognizer.record(source)
        text = recognizer.recognize_google(audio_data, language="es-AR")
        if text and text.strip():
            return text.strip()
    except Exception as e:
        print(f"[TARS Web] Fallback a Vosk offline ({e})")

    # 2. Fallback offline con Vosk
    if not vosk_model:
        return ""
    try:
        wf = wave.open(wav_path, "rb")
        if wf.getnchannels() != 1 or wf.getsampwidth() != 2 or wf.getframerate() != 16000:
            wf.close()
            return ""
        rec = vosk.KaldiRecognizer(vosk_model, 16000)
        rec.SetWords(True)
        results = []
        while True:
            data = wf.readframes(4000)
            if len(data) == 0:
                break
            if rec.AcceptWaveform(data):
                res = json.loads(rec.Result())
                if res.get("text"):
                    results.append(res["text"])
        final_res = json.loads(rec.FinalResult())
        if final_res.get("text"):
            results.append(final_res["text"])
        wf.close()
        return " ".join(results).strip()
    except Exception as e:
        print(f"[TARS Web] Error transcribiendo audio: {e}")
        return ""


def query_antigravity(prompt_text):
    print(f"[TARS Web] Consultando a Antigravity (rapido): {prompt_text}")
    try:
        import shutil
        agy_bin = shutil.which("agy") or os.path.expanduser("~/.local/bin/agy")
        if not os.path.exists(agy_bin) and os.path.exists("/usr/local/bin/agy"):
            agy_bin = "/usr/local/bin/agy"
        cmd = [
            agy_bin,
            "--model", "gemini-3.8-flash-low",
            "--mode", "accept-edits",
            "--dangerously-skip-permissions",
            "-p",
            f"El usuario te consulta desde su celular en la red local. Responde de forma concisa, en espanol rioplatense y directa (sin introducciones de relleno ni markdown excesivo). Si creas o buscas archivos, indica la ruta. Consulta: {prompt_text}"
        ]
        result = subprocess.check_output(cmd, stderr=subprocess.STDOUT, text=True, timeout=45)
        return result.strip()
    except subprocess.TimeoutExpired:
        return "La consulta en Antigravity tomo demasiado tiempo. Intenta con algo mas puntual."
    except subprocess.CalledProcessError as e:
        return f"Error ejecutando en Antigravity: {e.output[:150]}"
    except Exception as e:
        return f"No pude conectar con el cerebro de Antigravity: {e}"


def get_all_devtools_page_targets():
    port_file = os.path.expanduser("~/.config/Antigravity/DevToolsActivePort")
    if not os.path.exists(port_file):
        return []
    try:
        with open(port_file, "r") as f:
            port = f.readline().strip()
        req = urllib.request.Request(f"http://127.0.0.1:{port}/json/list")
        with urllib.request.urlopen(req, timeout=1.5) as resp:
            targets = json.loads(resp.read().decode())
            return [t for t in targets if t.get("type") == "page"]
    except Exception as e:
        print(f"[TARS Web] Error obteniendo DevTools targets: {e}")
    return []


def get_devtools_ws_url():
    targets = get_all_devtools_page_targets()
    for t in targets:
        url = t.get("url", "")
        title = t.get("title", "")
        if "127.0.0.1" in url or "localhost" in url or "/c/" in url or "antigravity" in url.lower() or "Antigravity" in title:
            return t.get("webSocketDebuggerUrl")
    if targets:
        return targets[0].get("webSocketDebuggerUrl")
    return None


def eval_in_antigravity(js_expr, ws_url=None):
    if not ws_url:
        ws_url = get_devtools_ws_url()
    if not ws_url:
        return None
    try:
        with connect(ws_url, open_timeout=2.0) as ws:
            req_id = int(time.time() * 1000) % 100000
            msg = {
                "id": req_id,
                "method": "Runtime.evaluate",
                "params": {
                    "expression": js_expr,
                    "returnByValue": True
                }
            }
            ws.send(json.dumps(msg))
            deadline = time.monotonic() + 2.5
            while time.monotonic() < deadline:
                remaining = max(0.05, deadline - time.monotonic())
                res_str = ws.recv(timeout=remaining)
                res = json.loads(res_str)
                if res.get("id") == req_id:
                    result = res.get("result", {}).get("result", {})
                    return result.get("value")
            return None
    except Exception as e:
        print(f"[TARS Web] Error evaluando en Antigravity via CDP: {e}")
        return None


def clean_convo_id(raw_id, prefer_id=None):
    if not raw_id or not isinstance(raw_id, str):
        return ""
    try:
        raw_id = urllib.parse.unquote(raw_id).strip()
    except Exception:
        raw_id = str(raw_id).strip()

    raw_id = raw_id.replace("/c/", "").split("?")[0].strip()
    brain_dir = os.path.expanduser("~/.gemini/antigravity/brain")

    # Si es exactamente una conversación existente en disco
    if os.path.exists(os.path.join(brain_dir, raw_id)) and os.path.isdir(os.path.join(brain_dir, raw_id)):
        return raw_id

    # Buscar UUIDs estándar (36 chars)
    uuids = re.findall(r'[a-f0-9]{8}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{12}', raw_id, re.IGNORECASE)
    if not uuids:
        uuids = re.findall(r'[a-f0-9\-]{20,}', raw_id, re.IGNORECASE)

    if not uuids:
        return raw_id if os.path.exists(os.path.join(brain_dir, raw_id)) else ""

    if prefer_id and prefer_id in uuids:
        return prefer_id

    # Si hay múltiples UUIDs (ej. split panes id1+id2), elegir el que exista en disco con transcript más reciente
    best_id = uuids[0]
    best_mtime = -1
    for uid in uuids:
        p = os.path.join(brain_dir, uid, ".system_generated", "logs", "transcript.jsonl")
        if os.path.exists(p):
            mtime = os.path.getmtime(p)
            if mtime > best_mtime:
                best_mtime = mtime
                best_id = uid
        elif os.path.exists(os.path.join(brain_dir, uid)) and best_mtime < 0:
            best_id = uid

    return best_id


def get_current_antigravity_convo_id(prefer_id=None):
    js = """(() => {
        // 1. Vista de conversación actualmente abierta en pantalla
        const view = document.querySelector('[data-testid="conversation-view"]');
        if (view && view.getAttribute('data-cascade-id')) {
            return view.getAttribute('data-cascade-id');
        }
        // 2. Pathname de URL si usa /c/
        const path = window.location.pathname || '';
        if (path.includes('/c/')) {
            return decodeURIComponent(path.replace('/c/', '').split('?')[0]);
        }
        // 3. Fila seleccionada en el sidebar de Antigravity
        const activeRow = document.querySelector('[data-testid="conversation-row-sidebar"][data-selected="true"]');
        if (activeRow && activeRow.getAttribute('data-cascade-id')) {
            return activeRow.getAttribute('data-cascade-id');
        }
        const activeLink = document.querySelector('a[href*="/c/"][class*="active"], [data-selected="true"] a[href*="/c/"]');
        if (activeLink && activeLink.getAttribute('href')) {
            return activeLink.getAttribute('href').replace('/c/', '').split('?')[0];
        }
        return '';
    })()"""
    val = eval_in_antigravity(js)
    if val and isinstance(val, str) and len(val) > 10:
        cleaned = clean_convo_id(val.strip(), prefer_id=prefer_id)
        if cleaned:
            return cleaned
    return None


def clean_chat_title(raw_title):
    if not raw_title:
        return ""
    # Quitar emojis
    title = re.sub(r'[\U00010000-\U0010ffff\u2600-\u27bf\u2300-\u23ff\u2b50]', '', raw_title)
    # Quitar palabras de control de interfaz
    title = re.sub(r'\b(Delete|Archive|Rename|Pin|Active|Cerrar|Eliminar)\b', '', title, flags=re.IGNORECASE)
    # Reemplazar parentesis por guiones para cumplir con la regla del proyecto
    title = title.replace('(', ' - ').replace(')', '')
    # Normalizar espacios y guiones sueltos
    title = re.sub(r'\s+-\s*$', '', title)
    title = re.sub(r'^\s*-\s*', '', title)
    title = re.sub(r'-\s*-+', '-', title)
    title = re.sub(r'\s+', ' ', title).strip()
    return title[:50].strip()


PINNED_CHATS_CACHE_FILE = os.path.join(DEFAULT_CONFIG_DIR, "tars_pinned_chats.json")
CHAT_LAST_USED_FILE = os.path.join(DEFAULT_CONFIG_DIR, "tars_chat_last_used.json")


def _read_pinned_chats_cache():
    try:
        if os.path.exists(PINNED_CHATS_CACHE_FILE):
            with open(PINNED_CHATS_CACHE_FILE, "r", encoding="utf-8") as f:
                data = json.load(f)
            if isinstance(data, list):
                return {clean_convo_id(x) for x in data if clean_convo_id(x)}
    except Exception:
        pass
    return set()


def _write_pinned_chats_cache(pinned_ids):
    try:
        cleaned = sorted({clean_convo_id(x) for x in (pinned_ids or []) if clean_convo_id(x)})
        _write_json_atomic(PINNED_CHATS_CACHE_FILE, cleaned, mode=0o600)
    except Exception:
        pass


def _read_chat_last_used():
    try:
        if os.path.exists(CHAT_LAST_USED_FILE):
            with open(CHAT_LAST_USED_FILE, "r", encoding="utf-8") as f:
                data = json.load(f)
            if isinstance(data, dict):
                return {str(k): float(v) for k, v in data.items() if v}
    except Exception:
        pass
    return {}


def _touch_chat_last_used(chat_id):
    cid = clean_convo_id(chat_id) or str(chat_id or "").strip()
    if not cid:
        return
    try:
        data = _read_chat_last_used()
        data[cid] = time.time()
        if len(data) > 200:
            items = sorted(data.items(), key=lambda kv: kv[1], reverse=True)[:200]
            data = dict(items)
        _write_json_atomic(CHAT_LAST_USED_FILE, data, mode=0o600)
    except Exception:
        pass


def _get_convo_disk_mtime(convo_id):
    cid = clean_convo_id(convo_id)
    if not cid:
        return 0.0
    brain_dir = os.path.expanduser("~/.gemini/antigravity/brain")
    t_path = os.path.join(brain_dir, cid, ".system_generated", "logs", "transcript.jsonl")
    if os.path.exists(t_path):
        try:
            return float(os.path.getmtime(t_path))
        except OSError:
            pass
    c_dir = os.path.join(brain_dir, cid)
    if os.path.isdir(c_dir):
        try:
            return float(os.path.getmtime(c_dir))
        except OSError:
            pass
    return 0.0


def _get_antigravity_pinned_ids_from_disk():
    """Busca posibles metadatos locales de chats pineados en ~/.gemini/antigravity."""
    found = set()
    ag_dir = os.path.expanduser("~/.gemini/antigravity")
    if not os.path.isdir(ag_dir):
        return found
    candidate_names = ("pinned_conversations.json", "pinned_chats.json", "pinned.json", "state.json")
    for fname in candidate_names:
        fpath = os.path.join(ag_dir, fname)
        if not os.path.isfile(fpath):
            continue
        try:
            with open(fpath, "r", encoding="utf-8", errors="ignore") as f:
                raw = json.load(f)
            if isinstance(raw, list):
                for item in raw:
                    cid = clean_convo_id(item.get("id") if isinstance(item, dict) else str(item))
                    if cid:
                        found.add(cid)
            elif isinstance(raw, dict):
                for key in ("pinned", "pinnedIds", "pinned_ids", "pinnedConversations", "pinned_conversations"):
                    val = raw.get(key)
                    if isinstance(val, list):
                        for item in val:
                            cid = clean_convo_id(item.get("id") if isinstance(item, dict) else str(item))
                            if cid:
                                found.add(cid)
        except Exception:
            continue
    return found


def get_chats_from_disk(pinned_ids=None):
    """Busca conversaciones de usuario en ~/.gemini/antigravity/brain excluyendo subagentes y tareas tecnicas."""
    brain_dir = os.path.expanduser("~/.gemini/antigravity/brain")
    if not os.path.exists(brain_dir):
        return []

    pinned_set = {clean_convo_id(x) for x in (pinned_ids or []) if clean_convo_id(x)}
    chats = []
    regular_count = 0
    found_pinned = set()
    subagent_patterns = [
        "you are a ", "you are an ", "you are the ", "worker subagent",
        "tu misión como", "tu mision como", "resume work at",
        "audita todos los archivos", "audita las dependencias",
        "escribe la documentacion", "teamwork_preview",
        "sentinel", "initialize your state"
    ]

    try:
        entries = []
        for convo_id in os.listdir(brain_dir):
            if convo_id.startswith(".") or convo_id == "tempmediaStorage" or len(convo_id) < 20:
                continue
            transcript_path = os.path.join(brain_dir, convo_id, ".system_generated", "logs", "transcript.jsonl")
            if not os.path.exists(transcript_path):
                continue
            try:
                mtime = os.path.getmtime(transcript_path)
                entries.append((mtime, convo_id, transcript_path))
            except Exception:
                continue

        # Ordenar por modificacion mas reciente
        entries.sort(key=lambda x: x[0], reverse=True)

        for mtime, convo_id, transcript_path in entries:
            is_pinned = convo_id in pinned_set
            if regular_count >= 45 and not is_pinned:
                if pinned_set and len(found_pinned) >= len(pinned_set):
                    break
                continue

            title = None
            is_subagent = False
            has_user_prompt = False

            try:
                with open(transcript_path, "r", encoding="utf-8", errors="ignore") as f:
                    for idx, line in enumerate(f):
                        if idx > 25:
                            break
                        try:
                            step = json.loads(line)

                            # 1. Subagentes reportan mediante send_message
                            tool_calls = step.get("tool_calls", [])
                            if isinstance(tool_calls, list):
                                for tc in tool_calls:
                                    if isinstance(tc, dict) and tc.get("name") == "send_message":
                                        is_subagent = True
                                        break
                            if is_subagent:
                                break

                            content = step.get("content", "")
                            if isinstance(content, str):
                                c_lower = content.lower()
                                if any(pat in c_lower for pat in subagent_patterns):
                                    is_subagent = True
                                    break

                                # Extraer titulo si tiene USER Objective oficial
                                if not title and "# user objective:" in c_lower:
                                    obj_match = re.search(r"#\s*USER Objective:\s*([^\n\r]+)", content, re.IGNORECASE)
                                    if obj_match:
                                        raw_t = obj_match.group(1).strip()
                                        if raw_t and not raw_t.startswith("{{") and len(raw_t) > 3:
                                            title = clean_chat_title(raw_t)

                                # Extraer del primer prompt explicito del usuario
                                if step.get("type") == "USER_INPUT" and step.get("source") == "USER_EXPLICIT":
                                    has_user_prompt = True
                                    if not title:
                                        match = re.search(r"<USER_REQUEST>\s*(.*?)\s*</USER_REQUEST>", content, re.DOTALL)
                                        prompt_text = match.group(1).strip() if match else content.strip()
                                        p_lower = prompt_text.lower()
                                        if any(pat in p_lower for pat in subagent_patterns):
                                            is_subagent = True
                                            break

                                        lines = [l.strip() for l in prompt_text.split("\n") if l.strip()]
                                        if lines:
                                            first_line = lines[0]
                                            # Limpiar prefijos markdown
                                            first_line = re.sub(r'^[#\-\*\s]+', '', first_line)
                                            if first_line.lower().startswith("teamwork project prompt"):
                                                # Buscar siguiente linea util
                                                for extra_l in lines[1:4]:
                                                    clean_ex = re.sub(r'^[#\-\*\s]+', '', extra_l).strip()
                                                    if clean_ex and len(clean_ex) > 4 and not clean_ex.startswith("Working directory"):
                                                        first_line = clean_ex
                                                        break
                                            if first_line and len(first_line) > 3:
                                                title = clean_chat_title(first_line)
                        except Exception:
                            pass
            except Exception:
                continue

            if not is_pinned and (is_subagent or not has_user_prompt):
                continue

            if not title:
                title = f"Conversacion {convo_id[:8]}"

            chats.append({"id": convo_id, "title": title, "mtime": mtime, "pinned": is_pinned})
            if is_pinned:
                found_pinned.add(convo_id)
            else:
                regular_count += 1
            if regular_count >= 45 and (not pinned_set or len(found_pinned) >= len(pinned_set)):
                break

    except Exception as e:
        print(f"[TARS Web] Error leyendo chats de disco: {e}")

    return chats


def get_antigravity_chats():
    """Obtiene todos los chats abiertos y pineados en Antigravity via CDP y los combina con los chats recientes del usuario ordenados por pineados y ultimo uso."""
    page_targets = get_all_devtools_page_targets()
    dom_chats = []
    dom_pinned_ids = set()
    active_ids = set()
    current_id = ""
    cdp_scanned_sidebar = False

    js_scan = r"""
    (() => {
        const rawPath = window.location.pathname.replace('/c/', '').split('?')[0];
        const curIds = decodeURIComponent(rawPath).split('+').map(s => s.trim()).filter(Boolean);
        const curId = curIds[0] || '';
        const foundMap = new Map();
        let orderCounter = 0;

        const add = (id, rawTitle, isAct, isPinned, projectName, isLoading, ageLabel, orderIdx) => {
            if (!id) return;
            if (id.length < 20 || !/^[a-f0-9\-]+$/i.test(id)) return;
            let t = (rawTitle || '').replace(/\s+/g, ' ').trim();
            t = t.replace(/\b(Delete|Archive|Rename|Pin|Unpin|Active|Cerrar|Eliminar|Fijar|Desfijar|This computer)\b/gi, '').trim();
            const activeMatch = Boolean(isAct || curIds.includes(id));
            const prev = foundMap.get(id);
            if (prev) {
                if (!prev.title && t) prev.title = t;
                prev.active = prev.active || activeMatch;
                prev.pinned = prev.pinned || Boolean(isPinned);
                if (!prev.project && projectName) prev.project = projectName;
                prev.is_loading = prev.is_loading || Boolean(isLoading);
                if (!prev.age_label && ageLabel) prev.age_label = ageLabel;
                if (typeof orderIdx === 'number' && (prev.sidebar_order === null || orderIdx < prev.sidebar_order)) {
                    prev.sidebar_order = orderIdx;
                }
                return;
            }
            foundMap.set(id, {
                id: id,
                title: t,
                active: activeMatch,
                pinned: Boolean(isPinned),
                project: projectName || '',
                is_loading: Boolean(isLoading),
                age_label: ageLabel || '',
                sidebar_order: (typeof orderIdx === 'number') ? orderIdx : null
            });
        };

        const sidebar = document.querySelector('[data-testid="conversation-list-sidebar"]');
        let scannedSidebar = false;
        if (sidebar) {
            scannedSidebar = true;
            let section = 'other';
            let currentProject = '';
            const walk = (el) => {
                if (!el || !el.getAttribute) return;
                const tid = el.getAttribute('data-testid') || '';
                if (tid === 'pinned-section-header') {
                    section = 'pinned';
                    currentProject = '';
                } else if (tid === 'section-header') {
                    const st = (el.innerText || '').trim().toLowerCase();
                    if (st.startsWith('pinned') || st.startsWith('fijad')) {
                        section = 'pinned';
                        currentProject = '';
                    } else if (st.startsWith('project')) {
                        section = 'projects';
                    }
                } else if (tid === 'project-header-name') {
                    currentProject = (el.innerText || '').replace(/\s+/g, ' ').trim();
                    section = 'projects';
                } else if (tid === 'conversation-row-sidebar') {
                    const a = el.querySelector('a[href*="/c/"]');
                    if (a) {
                        const m = (a.getAttribute('href') || '').match(/\/c\/([a-f0-9\-]{20,})/);
                        if (m) {
                            let t = (a.getAttribute('aria-label') || '').trim();
                            if (!t) {
                                const lines = (el.innerText || '').split('\n').map(s => s.trim()).filter(Boolean);
                                t = lines[0] || '';
                            }
                            const isLoading = Boolean(el.querySelector('[data-testid="status-loading-spinner"]'));
                            const rawLines = (el.innerText || '').split('\n').map(s => s.trim()).filter(Boolean);
                            let ageLabel = '';
                            for (let i = rawLines.length - 1; i >= 0; i--) {
                                const candidate = rawLines[i];
                                if (/^\d+[mhdw]$/i.test(candidate)) {
                                    ageLabel = candidate;
                                    break;
                                }
                            }
                            const isPinned = (section === 'pinned');
                            const proj = (section === 'projects') ? currentProject : '';
                            add(m[1], t, curIds.includes(m[1]), isPinned, proj, isLoading, ageLabel, orderCounter++);
                        }
                    }
                    return;
                }
                for (const ch of (el.children || [])) {
                    walk(ch);
                }
            };
            walk(sidebar);
        }

        if (!scannedSidebar) {
            const links = Array.from(document.querySelectorAll('a[href*="/c/"]'));
            links.forEach(a => {
                const m = (a.getAttribute('href') || '').match(/\/c\/([a-f0-9\-]{20,})/);
                if (m) {
                    let t = a.getAttribute('aria-label') || '';
                    if (!t) {
                        const l = a.innerText.split('\n').map(s => s.trim()).filter(Boolean);
                        t = l[0] || '';
                    }
                    add(m[1], t, curIds.includes(m[1]), false, '', false, '', orderCounter++);
                }
            });
        }

        if (curId && curId.length >= 20 && !foundMap.has(curId)) {
            let docT = (document.title || '').replace(/\s*-\s*Antigravity.*$/i, '').trim();
            add(curId, docT, true, false, '', false, '', null);
        }

        return { current_ids: curIds, current_id: curId, scanned_sidebar: scannedSidebar, found: Array.from(foundMap.values()) };
    })()
    """

    for target in page_targets:
        ws_url = target.get("webSocketDebuggerUrl")
        if not ws_url:
            continue
        try:
            res = eval_in_antigravity(js_scan, ws_url=ws_url)
            if isinstance(res, dict):
                raw_c_id = res.get("current_id") or ""
                c_id = clean_convo_id(raw_c_id)
                if c_id:
                    active_ids.add(c_id)
                    if not current_id:
                        current_id = c_id
                for raw_cid in res.get("current_ids", []):
                    clean_cid = clean_convo_id(raw_cid)
                    if clean_cid:
                        active_ids.add(clean_cid)
                found_list = res.get("found", [])
                if res.get("scanned_sidebar") or len(found_list) > 1:
                    cdp_scanned_sidebar = True
                for ch in found_list:
                    ch_id = clean_convo_id(ch.get("id"))
                    if ch_id:
                        ch["id"] = ch_id
                        if ch.get("pinned"):
                            dom_pinned_ids.add(ch_id)
                        dom_chats.append(ch)
        except Exception:
            pass

    disk_pinned_ids = _get_antigravity_pinned_ids_from_disk()
    if cdp_scanned_sidebar:
        known_pinned_ids = dom_pinned_ids | disk_pinned_ids
        _write_pinned_chats_cache(known_pinned_ids)
    else:
        known_pinned_ids = dom_pinned_ids | disk_pinned_ids | _read_pinned_chats_cache()

    # Recuperar lista curada de chats de usuario en disco garantizando todos los pineados
    disk_chats = get_chats_from_disk(pinned_ids=known_pinned_ids)
    last_used_map = _read_chat_last_used()

    # Mapear metadatos del DOM (titulo exacto, proyecto, edad, spinner, orden del sidebar)
    dom_meta_map = {}
    for ch in dom_chats:
        cid = ch.get("id")
        if not cid:
            continue
        t = ch.get("title", "").strip()
        t_clean = clean_chat_title(t)
        prev_meta = dom_meta_map.get(cid, {})
        meta = dict(prev_meta)
        if t_clean and not t_clean.lower().startswith("chat actual") and not t_clean.lower().startswith("conversacion"):
            meta["title"] = t_clean
        if ch.get("project") and not meta.get("project"):
            meta["project"] = ch.get("project")
        if ch.get("age_label") and not meta.get("age_label"):
            meta["age_label"] = ch.get("age_label")
        meta["is_loading"] = bool(meta.get("is_loading") or ch.get("is_loading"))
        if ch.get("sidebar_order") is not None:
            old_ord = meta.get("sidebar_order")
            if old_ord is None or int(ch["sidebar_order"]) < int(old_ord):
                meta["sidebar_order"] = int(ch["sidebar_order"])
        dom_meta_map[cid] = meta

    merged = []
    seen_ids = set()

    # 1. Incluir chats de disco (con metadatos exactos del DOM si existen)
    for c in disk_chats:
        cid = c["id"]
        if cid in seen_ids:
            continue
        seen_ids.add(cid)
        meta = dom_meta_map.get(cid, {})
        if meta.get("title"):
            c["title"] = meta["title"]
        c["active"] = (cid in active_ids) or (cid == current_id)
        c["pinned"] = (cid in known_pinned_ids) or bool(c.get("pinned"))
        c["project"] = meta.get("project", "")
        c["age_label"] = meta.get("age_label", "")
        c["is_loading"] = bool(meta.get("is_loading", False))
        c["sidebar_order"] = meta.get("sidebar_order")
        disk_mtime = float(c.get("mtime") or 0.0)
        used_ts = max(disk_mtime, float(last_used_map.get(cid) or 0.0))
        c["mtime"] = used_ts
        c["last_used"] = used_ts
        merged.append(c)

    # 2. Incluir cualquier chat detectado en DOM que no estuviera en disco
    for c in dom_chats:
        cid = c.get("id")
        if not cid or cid in seen_ids:
            continue
        seen_ids.add(cid)
        meta = dom_meta_map.get(cid, {})
        c_title = meta.get("title") or clean_chat_title(c.get("title") or f"Conversacion {cid[:8]}")
        is_act = (cid in active_ids) or (cid == current_id)
        disk_mtime = _get_convo_disk_mtime(cid)
        used_ts = max(disk_mtime, float(last_used_map.get(cid) or 0.0))
        if used_ts <= 0.0 and is_act:
            used_ts = time.time()
        merged.append({
            "id": cid,
            "title": c_title,
            "mtime": used_ts,
            "last_used": used_ts,
            "pinned": (cid in known_pinned_ids) or bool(c.get("pinned")),
            "active": is_act,
            "project": meta.get("project", ""),
            "age_label": meta.get("age_label", ""),
            "is_loading": bool(meta.get("is_loading", False)),
            "sidebar_order": meta.get("sidebar_order")
        })

    # Ordenar respetando prioridad: pineados primero, luego orden exacto del sidebar si existe, y por ultimo uso
    merged.sort(
        key=lambda x: (
            0 if x.get("pinned") else 1,
            0 if x.get("sidebar_order") is not None else 1,
            int(x["sidebar_order"]) if x.get("sidebar_order") is not None else 999999,
            -float(x.get("last_used") or x.get("mtime") or 0.0),
        )
    )

    local_name = format_friendly_pc_name(socket.gethostname())
    for c in merged:
        c["pc_id"] = "local"
        c["pc_name"] = local_name
        c["is_local"] = True
        c["pc_online"] = True

    current_id = clean_convo_id(current_id)
    if not current_id and merged:
        current_id = merged[0]["id"]
        merged[0]["active"] = True

    # Garantizar que los chats pineados siempre se incluyan sin ser recortados por el limite
    pinned_list = [c for c in merged if c.get("pinned")]
    unpinned_list = [c for c in merged if not c.get("pinned")]
    limit_unpinned = max(0, 35 - len(pinned_list))
    final_chats = pinned_list + unpinned_list[:limit_unpinned]

    return {"current_id": current_id, "chats": final_chats}


def switch_antigravity_chat(target):
    chats_data = get_antigravity_chats()
    chats = chats_data.get("chats", [])
    current_id = chats_data.get("current_id", "")

    if not chats:
        return {"success": False, "error": "No se encontraron chats disponibles en Antigravity"}

    target_id = None
    target_title = None

    if target == "siguiente":
        current_idx = 0
        for i, c in enumerate(chats):
            if c["id"] == current_id or c.get("active"):
                current_idx = i
                break
        next_idx = (current_idx + 1) % len(chats)
        target_id = chats[next_idx]["id"]
        target_title = chats[next_idx]["title"]

    elif target == "anterior":
        current_idx = 0
        for i, c in enumerate(chats):
            if c["id"] == current_id or c.get("active"):
                current_idx = i
                break
        prev_idx = (current_idx - 1) % len(chats)
        target_id = chats[prev_idx]["id"]
        target_title = chats[prev_idx]["title"]

    else:
        # 0. Si el target es un UUID o ruta limpia
        cleaned = clean_convo_id(target)
        if cleaned:
            target_id = cleaned
            for c in chats:
                if c["id"] == target_id:
                    target_title = c["title"]
                    break

        # 1. Coincidencia exacta por ID en lista de chats
        if not target_id:
            for c in chats:
                if c["id"] == target:
                    target_id = c["id"]
                    target_title = c["title"]
                    break

        # 2. Coincidencia por subcadena en el titulo
        if not target_id:
            query = target.lower().strip()
            for c in chats:
                if query in c["title"].lower():
                    target_id = c["id"]
                    target_title = c["title"]
                    break

        # 3. Coincidencia aproximada de palabras
        if not target_id:
            query_words = target.lower().split()
            for c in chats:
                t_lower = c["title"].lower()
                if any(w in t_lower for w in query_words if len(w) > 3):
                    target_id = c["id"]
                    target_title = c["title"]
                    break

    if not target_id:
        return {"success": False, "error": f"No se encontro ningun chat con '{target}'"}

    # Ejecutar click en el enlace mediante CDP (parametros serializados con json.dumps para evitar inyeccion JS)
    safe_target_id_json = json.dumps(str(target_id))
    safe_target_title_json = json.dumps(str(target_title or ""))
    js_click = f"""
    (() => {{
        const targetId = {safe_target_id_json};
        const safeCss = (typeof CSS !== 'undefined' && CSS.escape) ? CSS.escape(targetId) : targetId.replace(/[^a-zA-Z0-9_-]/g, '');
        const pill = document.querySelector('[data-testid="convo-pill-' + safeCss + '"], [data-testid="conversation-item-' + safeCss + '"], [data-convo-id="' + safeCss + '"]');
        if (pill) {{
            const btn = pill.closest('[role="button"]') || pill;
            btn.click();
            const title = pill.innerText.trim() || targetId;
            return {{ success: true, id: targetId, title: title }};
        }}
        const link = document.querySelector('a[href*="/c/' + safeCss + '"]');
        if (link) {{
            link.click();
            const title = link.getAttribute('aria-label') || link.innerText.trim().replace(/\\n+/g, ' ');
            return {{ success: true, id: targetId, title: title }};
        }}
        const search = window.location.search || '';
        window.location.href = '/c/' + encodeURIComponent(targetId) + search;
        return {{ success: true, id: targetId, title: {safe_target_title_json} }};
    }})()
    """
    res = eval_in_antigravity(js_click)
    if isinstance(res, dict) and res.get("success"):
        return {"success": True, "id": target_id, "title": target_title or res.get("title")}

    return {"success": False, "error": res.get("error") if isinstance(res, dict) else "Error al cambiar chat"}


def create_antigravity_new_chat():
    """Crea una nueva conversacion en Antigravity haciendo click en new-conversation-button via CDP."""
    js_click = r"""(() => {
        const beforePath = window.location.pathname;
        const btn = document.querySelector('[data-testid="new-conversation-button"], a[href="/"], button[aria-label*="New Conversation" i]');
        if (!btn) return { ok: false, error: 'NO_NEW_CHAT_BTN' };
        btn.click();
        return { ok: true, before: beforePath };
    })()"""
    res = eval_in_antigravity(js_click)
    if not isinstance(res, dict) or not res.get("ok"):
        return {"success": False, "error": (res.get("error") if isinstance(res, dict) else "Sin conexion CDP con Antigravity")}
    before = res.get("before", "")
    for _ in range(10):
        time.sleep(0.18)
        cur = get_current_antigravity_convo_id()
        if cur and f"/c/{cur}" != before:
            return {"success": True, "id": cur, "title": "Nueva conversacion"}
    cur = get_current_antigravity_convo_id() or ""
    return {"success": True, "id": cur, "title": "Nueva conversacion"}


async def handle_antigravity_new_chat(request):
    try:
        if is_remote_pc_active():
            rem_ip = get_active_pc_ip()
            rem_res = await asyncio.to_thread(remote_api_request, rem_ip, "/api/antigravity/new_chat", "POST", {})
            if isinstance(rem_res, dict) and not rem_res.get("_proxy_error"):
                return web.json_response(rem_res)
        res = await asyncio.to_thread(create_antigravity_new_chat)
        return web.json_response(res)
    except Exception as e:
        return web.json_response({"success": False, "error": str(e)}, status=500)


import threading
_ide_send_lock = threading.Lock()
LAST_CANCEL_TIMESTAMP = 0.0

def cdp_call(ws, req_id, method, params=None, timeout=1.5):
    msg = {"id": req_id, "method": method}
    if params:
        msg["params"] = params
    ws.send(json.dumps(msg))
    end_t = time.time() + timeout
    while time.time() < end_t:
        try:
            r = json.loads(ws.recv(timeout=0.5))
            if r.get("id") == req_id:
                return r
        except Exception:
            pass
    return {}

def cancel_antigravity_ide():
    global LAST_CANCEL_TIMESTAMP
    LAST_CANCEL_TIMESTAMP = time.time()
    # Detener también cualquier voz TTS que esté sonando en la PC
    try:
        subprocess.run(["pkill", "-9", "-f", "ffplay.*antigravity_response"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        subprocess.run(["pkill", "-9", "-f", "tars_player.py"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        subprocess.run(["pkill", "-9", "-f", "paplay.*antigravity_response"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    except Exception:
        pass

    ws_url = get_devtools_ws_url()
    if not ws_url:
        return {"success": False, "error": "No se encontró conexión CDP con Antigravity"}

    try:
        with connect(ws_url, open_timeout=2.5) as ws:
            try:
                ws.send(json.dumps({"id": 900, "method": "Page.bringToFront"}))
                ws.recv(timeout=0.4)
            except Exception:
                pass
            try:
                ws.send(json.dumps({"id": 901, "method": "Emulation.setFocusEmulationEnabled", "params": {"enabled": True}}))
                ws.recv(timeout=0.4)
            except Exception:
                pass

            cancel_js = """(() => {
                const selectors = [
                    '[data-tooltip-id="input-send-button-cancel-tooltip"]',
                    'button[aria-label*="Cancel"]',
                    'button[aria-label="Stop execution"]',
                    'button[aria-label*="Stop"]',
                    'button[aria-label*="stop"]',
                    'button[aria-label*="Detener"]'
                ];
                let clicked = false;
                for (const sel of selectors) {
                    const btns = Array.from(document.querySelectorAll(sel));
                    for (const btn of btns) {
                        const r = btn.getBoundingClientRect();
                        if (!btn.disabled && r.width > 0 && r.height > 0) {
                            btn.click();
                            clicked = true;
                        }
                    }
                    if (clicked) break;
                }
                const ed = document.querySelector('[aria-label="Message input"]');
                if (ed && ed.innerText.trim().length > 0) {
                    ed.focus();
                    document.execCommand('selectAll', false, null);
                    document.execCommand('delete', false, null);
                }
                return clicked;
            })()"""

            stopped = False
            for attempt in range(8):
                ws.send(json.dumps({
                    "id": 910 + attempt,
                    "method": "Runtime.evaluate",
                    "params": {"expression": cancel_js, "returnByValue": True}
                }))
                try:
                    res = json.loads(ws.recv(timeout=0.8))
                    if res.get("result", {}).get("result", {}).get("value") is True:
                        stopped = True
                        break
                except Exception:
                    pass
                time.sleep(0.15)

            if not stopped:
                # Fallback: enviar atajo nativo Ctrl+D (Cancel en Antigravity IDE)
                ws.send(json.dumps({"id": 930, "method": "Input.dispatchKeyEvent", "params": {"type": "keyDown", "modifiers": 2, "windowsVirtualKeyCode": 68, "key": "d", "code": "KeyD"}}))
                try:
                    ws.recv(timeout=0.4)
                except Exception:
                    pass
                ws.send(json.dumps({"id": 931, "method": "Input.dispatchKeyEvent", "params": {"type": "keyUp", "modifiers": 2, "windowsVirtualKeyCode": 68, "key": "d", "code": "KeyD"}}))
                try:
                    ws.recv(timeout=0.4)
                except Exception:
                    pass

            print(f"[TARS Web] Procesamiento cancelado en Antigravity IDE (stopped_btn={stopped})")
            return {"success": True, "stopped": stopped}
    except Exception as e:
        print(f"[TARS Web] Error cancelando en Antigravity via CDP: {e}")
        return {"success": False, "error": str(e)}


def send_to_antigravity_ide(text, target_chat_id=None, file_paths=None):
    send_start_ts = time.time()
    if send_start_ts - LAST_CANCEL_TIMESTAMP < 1.5:
        print("[TARS Web] Inyección abortada antes de iniciar por cancelación reciente.")
        return False

    ws_url = get_devtools_ws_url()
    if not ws_url:
        print("[TARS Web] DevTools WS no disponible para inyectar texto.")
        return False

    with _ide_send_lock:
        if time.time() - LAST_CANCEL_TIMESTAMP < 2.0 or LAST_CANCEL_TIMESTAMP >= send_start_ts:
            print("[TARS Web] Inyección abortada al tomar lock por cancelación del usuario.")
            return False
        try:
            # 0. Si el usuario indico un chat especifico, asegurar que la ventana de Antigravity este en ese chat
            if target_chat_id:
                clean_target = clean_convo_id(target_chat_id)
                curr_id = get_current_antigravity_convo_id(prefer_id=clean_target)
                if clean_target and curr_id and curr_id != clean_target:
                    print(f"[TARS Web] Cambiando chat activo de Antigravity de {curr_id} a {clean_target}...")
                    switch_antigravity_chat(clean_target)
                    time.sleep(0.5)

            with connect(ws_url, open_timeout=3) as ws:
                # 0.5 Forzar foco emulado en Chromium para que funcione aunque la ventana este en segundo plano o pantalla apagada
                try:
                    ws.send(json.dumps({"id": 90, "method": "Page.bringToFront"}))
                    ws.recv(timeout=0.5)
                except Exception:
                    pass
                try:
                    ws.send(json.dumps({"id": 91, "method": "Emulation.setFocusEmulationEnabled", "params": {"enabled": True}}))
                    ws.recv(timeout=0.5)
                except Exception:
                    pass

                # 0.8 Si hay archivos adjuntos (imagenes, pdf, docs, codigo), inyectarlos mediante DOM.setFileInputFiles
                if file_paths and len(file_paths) > 0:
                    try:
                        valid_files = [os.path.abspath(f) for f in file_paths if os.path.exists(f)]
                        if valid_files:
                            r_eval = cdp_call(ws, 95, "Runtime.evaluate", {"expression": "document.querySelector('input[type=file]')"})
                            obj_id = r_eval.get("result", {}).get("result", {}).get("objectId")
                            if obj_id:
                                cdp_call(ws, 96, "DOM.setFileInputFiles", {"files": valid_files, "objectId": obj_id})
                                time.sleep(0.4)
                                print(f"[TARS Web] Adjuntos inyectados a Antigravity ({len(valid_files)} archivos): {valid_files}")
                    except Exception as e_file:
                        print(f"[TARS Web] Error adjuntando archivos via CDP: {e_file}")

                # 1. Si Antigravity esta generando una respuesta (boton Stop/Cancel visible), esperar a que termine (hasta 60s)
                busy_expr = """(() => {
                    const stop = document.querySelector('[data-tooltip-id="input-send-button-cancel-tooltip"], button[aria-label*="Cancel"], button[aria-label*="Stop"], button[aria-label*="stop"], button[aria-label*="Detener"]');
                    return Boolean(stop);
                })()"""
                for _ in range(240):  # 240 * 0.25s = 60s
                    if LAST_CANCEL_TIMESTAMP >= send_start_ts:
                        return False
                    ws.send(json.dumps({
                        "id": 99,
                        "method": "Runtime.evaluate",
                        "params": {"expression": busy_expr, "returnByValue": True}
                    }))
                    try:
                        res = json.loads(ws.recv(timeout=1))
                        is_busy = res.get("result", {}).get("result", {}).get("value")
                        if not is_busy:
                            break
                    except Exception:
                        break
                    time.sleep(0.25)

                # 2. Esperar de forma activa a que el input de Lexical este montado y enfocarlo (hasta 4s)
                focus_expr = """(() => {
                    const el = document.querySelector('[aria-label="Message input"]');
                    if (el) {
                        el.focus();
                        return true;
                    }
                    return false;
                })()"""
                focused = False
                for _ in range(40):
                    if LAST_CANCEL_TIMESTAMP >= send_start_ts:
                        return False
                    ws.send(json.dumps({
                        "id": 101,
                        "method": "Runtime.evaluate",
                        "params": {"expression": focus_expr, "returnByValue": True}
                    }))
                    try:
                        res = json.loads(ws.recv(timeout=1))
                        if res.get("result", {}).get("result", {}).get("value") is True:
                            focused = True
                            break
                    except Exception:
                        pass
                    time.sleep(0.1)

                if not focused:
                    print("[TARS Web] Error: No se encontro el input de Antigravity para inyectar.")
                    return False

                # Si el usuario solo envio archivos sin texto, poner un prompt descriptivo por defecto
                prompt_to_send = text.strip() if (text and text.strip()) else "Por favor analizá los archivos / imágenes adjuntos."

                # 3. Borrar cualquier texto residual (Ctrl+A -> Backspace)
                ws.send(json.dumps({"id": 102, "method": "Input.dispatchKeyEvent", "params": {"type": "keyDown", "modifiers": 2, "windowsVirtualKeyCode": 65, "key": "a", "code": "KeyA"}}))
                ws.recv(timeout=1)
                ws.send(json.dumps({"id": 103, "method": "Input.dispatchKeyEvent", "params": {"type": "keyUp", "modifiers": 2, "windowsVirtualKeyCode": 65, "key": "a", "code": "KeyA"}}))
                ws.recv(timeout=1)
                ws.send(json.dumps({"id": 104, "method": "Input.dispatchKeyEvent", "params": {"type": "keyDown", "windowsVirtualKeyCode": 8, "key": "Backspace", "code": "Backspace"}}))
                ws.recv(timeout=1)
                ws.send(json.dumps({"id": 105, "method": "Input.dispatchKeyEvent", "params": {"type": "keyUp", "windowsVirtualKeyCode": 8, "key": "Backspace", "code": "Backspace"}}))
                ws.recv(timeout=1)

                if LAST_CANCEL_TIMESTAMP >= send_start_ts:
                    return False

                # 4. Insertar el texto a traves de CDP Input domain (nativo en el render de Chrome)
                ws.send(json.dumps({
                    "id": 106,
                    "method": "Input.insertText",
                    "params": {"text": prompt_to_send}
                }))
                ws.recv(timeout=1)

                # 4.5 Verificar que el texto haya entrado en Lexical; si no, inyectar con execCommand('insertText')
                verify_insert_expr = f"""(() => {{
                    const el = document.querySelector('[aria-label="Message input"]');
                    if (!el) return false;
                    if (el.innerText.trim().length === 0) {{
                        el.focus();
                        document.execCommand('insertText', false, {json.dumps(prompt_to_send)});
                    }}
                    return el.innerText.trim().length > 0;
                }})()"""
                ws.send(json.dumps({
                    "id": 1065,
                    "method": "Runtime.evaluate",
                    "params": {"expression": verify_insert_expr, "returnByValue": True}
                }))
                try:
                    ws.recv(timeout=1)
                except Exception:
                    pass

                # 5. Esperar de forma activa a que el boton de envio este habilitado y clickearlo (hasta 4s)
                click_expr = """(() => {
                    const btn = document.querySelector('button[aria-label="Send message"]');
                    if (btn && !btn.disabled) {
                        btn.click();
                        return true;
                    }
                    return false;
                })()"""
                clicked = False
                for _ in range(40):
                    if LAST_CANCEL_TIMESTAMP >= send_start_ts:
                        return False
                    time.sleep(0.1)
                    ws.send(json.dumps({
                        "id": 107,
                        "method": "Runtime.evaluate",
                        "params": {"expression": click_expr, "returnByValue": True}
                    }))
                    try:
                        res = json.loads(ws.recv(timeout=1))
                        if res.get("result", {}).get("result", {}).get("value") is True:
                            clicked = True
                            break
                    except Exception:
                        pass

                # Fallback por Enter si el boton no respondio pero el texto estaba en el input
                if not clicked and LAST_CANCEL_TIMESTAMP < send_start_ts:
                    ws.send(json.dumps({"id": 108, "method": "Input.dispatchKeyEvent", "params": {"type": "rawKeyDown", "windowsVirtualKeyCode": 13, "key": "Enter", "code": "Enter", "text": "\\r", "unmodifiedText": "\\r"}}))
                    ws.recv(timeout=1)
                    ws.send(json.dumps({"id": 109, "method": "Input.dispatchKeyEvent", "params": {"type": "keyUp", "windowsVirtualKeyCode": 13, "key": "Enter", "code": "Enter"}}))
                    ws.recv(timeout=1)
                    time.sleep(0.15)
                    check_empty_expr = """(() => {
                        const stop = document.querySelector('button[aria-label*="Cancel"], button[aria-label*="Stop"], button[aria-label*="stop"]');
                        return Boolean(stop);
                    })()"""
                    ws.send(json.dumps({"id": 110, "method": "Runtime.evaluate", "params": {"expression": check_empty_expr, "returnByValue": True}}))
                    try:
                        res = json.loads(ws.recv(timeout=1))
                        if res.get("result", {}).get("result", {}).get("value") is True:
                            clicked = True
                    except Exception:
                        pass

                print(f"[TARS Web] Mensaje inyectado en Antigravity via CDP (clicked={clicked}): {(prompt_to_send or '')[:50]}")
                return clicked
        except Exception as e:
            print(f"[TARS Web] Error inyectando texto via CDP: {e}")
            return False


UPLOADS_DIR = os.path.expanduser("~/.gemini/antigravity/scratch/TARS_uploads")
os.makedirs(UPLOADS_DIR, exist_ok=True)

def execute_pc_task(command_text, target_chat_id=None, file_paths=None):
    import re
    cmd_lower = command_text.lower().strip()
    cmd_clean = re.sub(r'[^a-z0-9 áéíóúñ]', '', cmd_lower)
    reply = ""
    media = []
    sent_to_ide = False
    aviso_opencode = ""

    # El cerebro lo decide el chat al que va el turno, no el switch global:
    # asi los chats de OpenCode y de Antigravity se pueden usar a la vez.
    cerebro_turno = cerebro_para_chat(target_chat_id)

    # Si hay archivos adjuntos y el cerebro no es OpenCode, enviarlos
    # prioritariamente a Antigravity IDE. Con OpenCode, los archivos van como
    # attachment del prompt (ver nivel del puente abajo).
    if file_paths and len(file_paths) > 0 and cerebro_turno != "opencode":
        if send_to_antigravity_ide(command_text, target_chat_id=target_chat_id, file_paths=file_paths):
            sent_to_ide = True
            return "Archivos inyectados en Antigravity IDE.", media, sent_to_ide

    # 0. Control y cambio de chats en Antigravity
    if "siguiente chat" in cmd_clean or "proximo chat" in cmd_lower or "avanzar chat" in cmd_lower or "otro chat" in cmd_lower:
        res = switch_antigravity_chat(target="siguiente")
        if res.get("success"):
            return f"Cambiado al chat: {res.get('title')}", media, sent_to_ide
        else:
            return f"No pude cambiar de chat: {res.get('error', 'desconocido')}", media, sent_to_ide

    if "chat anterior" in cmd_clean or "volver al chat" in cmd_lower or "retroceder chat" in cmd_lower:
        res = switch_antigravity_chat(target="anterior")
        if res.get("success"):
            return f"Cambiado al chat: {res.get('title')}", media, sent_to_ide
        else:
            return f"No pude cambiar de chat: {res.get('error', 'desconocido')}", media, sent_to_ide

    if "listar chats" in cmd_clean or "que chats hay" in cmd_lower or "cuales chats" in cmd_lower or "lista de chats" in cmd_lower or "mostrar chats" in cmd_lower:
        chats_info = get_antigravity_chats()
        chats = chats_info.get("chats", [])
        if not chats:
            return "No encontre chats abiertos en Antigravity.", media, sent_to_ide
        nombres = [f"- {c['title']}" + (" (activo)" if c.get('active') else "") for c in chats[:6]]
        total = len(chats)
        res_text = f"Hay {total} chats en la lista. Primeros:\n" + "\n".join(nombres)
        return res_text, media, sent_to_ide

    # Buscar comandos de cambio de chat en cualquier parte de la frase
    prefix_found = None
    for p in ["cambiar al chat de", "cambiar al chat", "cambiar a chat", "cambiar chat a", "cambiar chat de", "cambiar chat", "ir al chat de", "ir al chat", "abrir chat de", "abrir chat", "poner el chat de", "poner el chat", "cambiar a"]:
        if p in cmd_clean:
            prefix_found = p
            break
            
    if prefix_found:
        idx = cmd_clean.find(prefix_found)
        cleaned = cmd_clean[idx + len(prefix_found):].strip()
        # Limpiar si el usuario dijo "enviar" al final u otra cosa
        cleaned = cleaned.replace("enviar.", "").replace("enviar", "").strip()
        if not cleaned or cleaned == "de chat":
            res = switch_antigravity_chat(target="siguiente")
        else:
            res = switch_antigravity_chat(target=cleaned)
        if res.get("success"):
            return f"Cambiado al chat: {res.get('title')}", media, sent_to_ide
        else:
            return f"No encontre un chat que coincida con '{cleaned}'.", media, sent_to_ide

    # 1. Captura de pantalla (solo si es una orden explícita)
    screenshot_triggers = [
        "sacar captura", "saca captura", "tomar captura", "toma captura",
        "captura de pantalla", "screenshot", "hacer screenshot", "sacale captura"
    ]
    if any(st in cmd_clean for st in screenshot_triggers):
        img_name = f"screen_{int(time.time())}.png"
        img_path = os.path.join(MEDIA_DIR, img_name)
        try:
            subprocess.run(["gnome-screenshot", "-f", img_path], check=True, timeout=5)
            if os.path.exists(img_path):
                reply = "He tomado una captura de pantalla de la computadora."
                media.append({"type": "image", "url": f"/media/{img_name}", "name": img_name})
            else:
                reply = "No se pudo generar la captura de pantalla."
        except Exception as e:
            reply = f"Error tomando captura: {e}"
        return reply, media, sent_to_ide

    # 2. Control de Spotify / Multimedia (solo si son órdenes directas de reproducción)
    is_music_cmd = False
    if any(kw in cmd_clean for kw in ["pausa la musica", "pausar musica", "pausa musica", "pausar spotify", "pausa spotify", "parar musica", "parar spotify"]):
        subprocess.run(["playerctl", "pause"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        return "Reproduccion de Spotify pausada.", media, sent_to_ide
    elif any(kw in cmd_clean for kw in ["pone musica", "poner musica", "play musica", "reproducir musica", "reproduce musica", "reanudar musica", "play spotify", "pone spotify", "poner spotify"]):
        subprocess.run(["playerctl", "play"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        return "Reproduciendo musica en Spotify.", media, sent_to_ide
    elif any(kw in cmd_clean for kw in ["siguiente cancion", "proxima cancion", "pasar cancion", "cambiar cancion", "pasar de cancion", "tema siguiente", "proximo tema"]):
        subprocess.run(["playerctl", "next"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        return "Pasando a la siguiente cancion.", media, sent_to_ide
    elif any(kw in cmd_clean for kw in ["cancion anterior", "anterior cancion", "volver a la cancion", "tema anterior"]):
        subprocess.run(["playerctl", "previous"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        return "Volviendo a la cancion anterior.", media, sent_to_ide
    elif any(kw in cmd_clean for kw in ["que cancion suena", "que cancion es", "que cancion esta sonando", "que tema suena", "que tema esta sonando", "que suena"]):
        try:
            title = subprocess.check_output(["playerctl", "metadata", "title"], text=True, timeout=2).strip()
            artist = subprocess.check_output(["playerctl", "metadata", "artist"], text=True, timeout=2).strip()
            return f"Sonando ahora: {title} de {artist}.", media, sent_to_ide
        except Exception:
            return "Spotify no parece estar reproduciendo contenido en este momento.", media, sent_to_ide

    # 3. Creacion de archivos / notas (solo ordenes explicitas)
    if cmd_clean.startswith("crea un archivo de texto") or cmd_clean.startswith("crear archivo de texto") or cmd_clean.startswith("guardar nota rapida"):
        filename = f"nota_{int(time.time())}.txt"
        filepath = os.path.join(MEDIA_DIR, filename)
        content = f"Nota creada remotamente desde el celular:\n\n{command_text}\nFecha: {time.ctime()}\n"
        try:
            with open(filepath, "w", encoding="utf-8") as f:
                f.write(content)
            reply = f"He creado el archivo {filename} en el sistema."
            media.append({"type": "file", "url": f"/media/{filename}", "name": filename})
        except Exception as e:
            reply = f"Error creando archivo: {e}"
        return reply, media, sent_to_ide

    # 4. Abrir aplicaciones o paginas explicitas
    def _spawn_bg(cmd):
        proc = subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
        threading.Thread(target=proc.wait, daemon=True).start()

    if cmd_clean in ["abrir firefox", "abre firefox", "abrir navegador", "abre el navegador"]:
        _spawn_bg(["xdg-open", "https://google.com"])
        return "Abriendo el navegador Firefox en la PC.", media, sent_to_ide
    elif cmd_clean in ["abrir youtube", "abre youtube"]:
        _spawn_bg(["xdg-open", "https://youtube.com"])
        return "Abriendo YouTube en la PC.", media, sent_to_ide
    elif cmd_clean in ["abrir terminal", "abre terminal", "abrir una terminal", "abre la terminal"]:
        _spawn_bg(["gnome-terminal"])
        return "Abriendo una terminal en la PC.", media, sent_to_ide

    # 5. Estado general de TARS o suspension programada hasta las 8 AM
    if cmd_clean in ["como estas", "estado del sistema", "estado de tars", "reporte de estado"]:
        return "Todos los sistemas de TARS estan en linea y conectados a Antigravity.", media, sent_to_ide
    elif any(kw in cmd_clean for kw in ["suspender hasta las 8", "dormir hasta las 8", "descansar hasta las 8", "suspender pc hasta las 8", "apagar hasta las 8"]):
        script_path = os.path.join(BASE_DIR, "dormir_hasta_las_8.sh")
        _spawn_bg(["bash", "-c", 'sleep 4 && exec bash "$1" 08:00', "_", script_path])
        return "Perfecto. En 4 segundos la PC entrará en suspensión y volverá a encenderse sola a las 8 de la mañana con Antigravity listo. ¡Buenas noches!", media, sent_to_ide

    # 6. Cerebro OpenCode: nivel de degradacion entre los shortcuts y Antigravity.
    # El prompt viaja por el puente y el turno se sigue por eventos: la respuesta
    # la entrega /api/sync cuando el turno entra en idle, igual que con Antigravity.
    if cerebro_turno == "opencode":
        aviso_opencode = ""
        try:
            puente = get_puente_opencode()
            if puente is None:
                raise RuntimeError("El servicio de OpenCode no esta corriendo en esta PC.")
            chat_turno = str(target_chat_id or "").strip() or "tars_celular"
            archivos_adjuntos = None
            if file_paths:
                import mimetypes
                archivos_adjuntos = []
                for fpath in file_paths:
                    mime, _ = mimetypes.guess_type(fpath)
                    # Forma Tool.FileContent de la API: type + uri + mime
                    archivos_adjuntos.append({
                        "type": "file",
                        "uri": "file://" + fpath,
                        "mime": mime or "application/octet-stream",
                        "name": os.path.basename(fpath)
                    })
            resp_env = puente.enviar_prompt_chat(
                chat_turno, command_text,
                titulo="TARS celular" if chat_turno == "tars_celular" else None,
                agente=AGENTE_TARS,
                archivos=archivos_adjuntos
            )
            print(f"[TARS Web] Turno abierto por puente OpenCode (chat {chat_turno}, sesion {str(resp_env.get('session_id') or '')[-8:]}, entrega {resp_env.get('entrega', '')})")
            sent_to_ide = True
            return "Turno abierto en OpenCode.", media, sent_to_ide
        except Exception as e:
            aviso_opencode = f"OpenCode no respondio ({str(e)[:150]})."
            print(f"[TARS Web] Fallo el nivel OpenCode: {e}; degradando a Antigravity con aviso visible.")

    # 7. Para todo lo demas: Inyectar directamente a esta ventana activa de Antigravity IDE
    if send_to_antigravity_ide(command_text, target_chat_id=target_chat_id, file_paths=file_paths):
        sent_to_ide = True
        texto_ide = "Mensaje enviado a Antigravity en la computadora."
        if aviso_opencode:
            texto_ide = f"{aviso_opencode} {texto_ide}"
        return texto_ide, media, sent_to_ide

    # Fallback final si Antigravity IDE no esta abierto en el escritorio: agy
    ai_reply = query_antigravity(command_text)
    img_matches = re.findall(r'(/[\w\-./]+\.(?:png|jpg|jpeg|gif))', ai_reply)
    for img_path in img_matches:
        if os.path.isfile(img_path):
            try:
                resolved_img = Path(img_path).resolve(strict=True)
                if _is_sensitive_download_path(resolved_img):
                    continue
                img_name = _sanitize_download_filename(resolved_img.name)
                dest = os.path.join(MEDIA_DIR, img_name)
                if not os.path.exists(dest) and os.path.realpath(str(resolved_img)) != os.path.realpath(dest):
                    shutil.copy2(str(resolved_img), dest)
                media.append({"type": "image", "url": f"/media/{urllib.parse.quote(img_name)}", "name": img_name})
            except Exception:
                continue

    if aviso_opencode:
        ai_reply = f"{aviso_opencode} {ai_reply}" if ai_reply else aviso_opencode

    return ai_reply, media, sent_to_ide

# Handlers HTTP
async def handle_index(request):
    index_path = os.path.join(WEB_DIR, "index.html")
    if os.path.exists(index_path):
        return web.FileResponse(
            index_path,
            headers={
                "Cache-Control": "no-cache, no-store, must-revalidate",
                "Pragma": "no-cache",
                "Expires": "0"
            }
        )
    return web.Response(text="Interfaz de TARS no encontrada", status=404)

async def handle_chat(request):
    try:
        user_text = ""
        client_chat_id = None
        file_paths = []

        if request.content_type.startswith("multipart/"):
            reader = await request.multipart()
            while True:
                part = await reader.next()
                if not part:
                    break
                if part.name == "text":
                    user_text = (await part.read()).decode("utf-8", errors="ignore").strip()
                elif part.name == "chat_id":
                    client_chat_id = (await part.read()).decode("utf-8", errors="ignore").strip()
                elif part.name == "files":
                    orig_filename = part.filename or f"upload_{int(time.time())}.dat"
                    clean_name = re.sub(r'[^\w\-.]', '_', orig_filename)
                    saved_name = f"{int(time.time())}_{clean_name}"
                    dest = os.path.join(UPLOADS_DIR, saved_name)
                    written = 0
                    with open(dest, "wb") as f:
                        while True:
                            chunk = await part.read_chunk()
                            if not chunk:
                                break
                            written += len(chunk)
                            if written > MAX_UPLOAD_BYTES:
                                f.close()
                                try:
                                    os.remove(dest)
                                except OSError:
                                    pass
                                return web.json_response({"reply": "Archivo demasiado grande."}, status=413)
                            f.write(chunk)
                    file_paths.append(dest)
        else:
            data = await request.json()
            user_text = data.get("text", "").strip()
            client_chat_id = data.get("chat_id")

        if not user_text and not file_paths:
            return web.json_response({"reply": "No recibi ningun texto ni archivo."})

        if is_remote_pc_active():
            rem_ip = get_active_pc_ip()
            prompt_to_send = user_text if user_text else "Por favor analizá los archivos adjuntos."
            rem_res = await asyncio.to_thread(
                remote_api_request,
                rem_ip,
                "/api/chat",
                method="POST",
                json_body={"text": prompt_to_send, "chat_id": client_chat_id},
                timeout=6.0
            )
            if isinstance(rem_res, dict) and not rem_res.get("_proxy_error"):
                if rem_res.get("audio_url"):
                    await asyncio.to_thread(ensure_remote_media_cached, rem_ip, rem_res["audio_url"])
                for m in (rem_res.get("media") or []):
                    if isinstance(m, dict) and m.get("url"):
                        await asyncio.to_thread(ensure_remote_media_cached, rem_ip, m["url"])
                return web.json_response(rem_res)
            # Si falló la PC remota, continúa abajo y ejecuta la tarea en la PC local de inmediato

        # Verificacion de integraciones directas (Luces Tuya y Amigos de la Heladera)
        if user_text:
            res_luces = await asyncio.to_thread(procesar_intencion_luces, user_text)
            if res_luces and res_luces.get("mensaje"):
                reply_text = res_luces["mensaje"]
                audio_url = await generate_tts_file(reply_text)
                return web.json_response({
                    "reply": reply_text,
                    "audio_url": audio_url,
                    "integration": "luces_tuya"
                })

            res_heladera = await asyncio.to_thread(procesar_intencion_heladera, user_text)
            if res_heladera and res_heladera.get("mensaje"):
                reply_text = res_heladera["mensaje"]
                audio_url = await generate_tts_file(reply_text)
                return web.json_response({
                    "reply": reply_text,
                    "audio_url": audio_url,
                    "integration": "amigos_heladera"
                })

        reply_text, media, sent_to_ide = await asyncio.to_thread(
            execute_pc_task,
            user_text,
            target_chat_id=client_chat_id,
            file_paths=file_paths
        )
        if sent_to_ide:
            return web.json_response({
                "sent_to_ide": True,
                "user_text": user_text
            })

        audio_url = await generate_tts_file(reply_text)
        return web.json_response({
            "reply": reply_text,
            "media": media,
            "audio_url": audio_url
        })
    except Exception as e:
        return web.json_response({"reply": f"Error interno: {e}"}, status=500)

async def handle_audio(request):
    req_start = time.time()
    raw_path = ""
    wav_path = ""
    try:
        reader = await request.multipart()
        client_chat_id = None
        file_paths = []
        temp_id = uuid.uuid4().hex[:8]
        runtime_dir = os.path.join(os.environ.get("XDG_RUNTIME_DIR") or tempfile.gettempdir(), f"tars_audio_{os.getuid() if hasattr(os, 'getuid') else 0}")
        os.makedirs(runtime_dir, mode=0o700, exist_ok=True)
        try:
            os.chmod(runtime_dir, 0o700)
        except OSError:
            pass
        raw_path = os.path.join(runtime_dir, f"upload_{temp_id}.raw")
        wav_path = os.path.join(runtime_dir, f"upload_{temp_id}.wav")

        while True:
            field = await reader.next()
            if not field:
                break
            if field.name == "audio":
                written = 0
                with open(raw_path, "wb") as f:
                    while True:
                        chunk = await field.read_chunk()
                        if not chunk:
                            break
                        written += len(chunk)
                        if written > MAX_UPLOAD_BYTES:
                            f.close()
                            try:
                                os.remove(raw_path)
                            except OSError:
                                pass
                            return web.json_response({"reply": "Audio demasiado grande."}, status=413)
                        f.write(chunk)
            elif field.name == "chat_id":
                val = await field.read()
                client_chat_id = val.decode("utf-8", errors="ignore").strip()
            elif field.name == "files":
                orig_filename = field.filename or f"upload_{int(time.time())}.dat"
                clean_name = re.sub(r'[^\w\-.]', '_', orig_filename)
                saved_name = f"{int(time.time())}_{clean_name}"
                dest = os.path.join(UPLOADS_DIR, saved_name)
                written = 0
                with open(dest, "wb") as f:
                    while True:
                        chunk = await field.read_chunk()
                        if not chunk:
                            break
                        written += len(chunk)
                        if written > MAX_UPLOAD_BYTES:
                            f.close()
                            try:
                                os.remove(dest)
                            except OSError:
                                pass
                            return web.json_response({"reply": "Archivo demasiado grande."}, status=413)
                        f.write(chunk)
                file_paths.append(dest)

        if not os.path.exists(raw_path):
            return web.json_response({"reply": "No se envio ningun archivo de audio."}, status=400)

        if LAST_CANCEL_TIMESTAMP >= req_start:
            return web.json_response({"cancelled": True, "reply": "Envío cancelado."})

        # Convertir a WAV 16kHz mono con ffmpeg
        await asyncio.to_thread(
            subprocess.run,
            ["ffmpeg", "-y", "-protocol_whitelist", "file,pipe", "-i", raw_path, "-ar", "16000", "-ac", "1", wav_path],
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=True, timeout=15
        )

        user_text = await asyncio.to_thread(transcribe_wav, wav_path)

        if LAST_CANCEL_TIMESTAMP >= req_start:
            return web.json_response({
                "cancelled": True,
                "user_text": user_text or "[Cancelado]",
                "reply": "Procesamiento cancelado antes de enviar."
            })

        if not user_text:
            user_text = "[Audio no reconocido con claridad]"
            reply_text = "No pude entender con claridad el audio. Intenta hablar mas cerca del microfono."
            media = []
            audio_url = await generate_tts_file(reply_text)
            return web.json_response({
                "user_text": user_text,
                "reply": reply_text,
                "media": media,
                "audio_url": audio_url
            })
        else:
            if is_remote_pc_active():
                rem_ip = get_active_pc_ip()
                rem_res = await asyncio.to_thread(
                    remote_api_request,
                    rem_ip,
                    "/api/chat",
                    method="POST",
                    json_body={"text": user_text, "chat_id": client_chat_id}
                )
                if isinstance(rem_res, dict) and not rem_res.get("_proxy_error"):
                    if rem_res.get("audio_url"):
                        await asyncio.to_thread(ensure_remote_media_cached, rem_ip, rem_res["audio_url"])
                    for m in (rem_res.get("media") or []):
                        if isinstance(m, dict) and m.get("url"):
                            await asyncio.to_thread(ensure_remote_media_cached, rem_ip, m["url"])
                    rem_res["user_text"] = user_text
                    return web.json_response(rem_res)

            reply_text, media, sent_to_ide = await asyncio.to_thread(
                execute_pc_task,
                user_text,
                target_chat_id=client_chat_id,
                file_paths=file_paths
            )
            if sent_to_ide:
                return web.json_response({
                    "sent_to_ide": True,
                    "user_text": user_text
                })

            audio_url = await generate_tts_file(reply_text)
            return web.json_response({
                "user_text": user_text,
                "reply": reply_text,
                "media": media,
                "audio_url": audio_url
            })
    except Exception as e:
        print(f"[TARS Web] Error en endpoint de audio: {e}")
        return web.json_response({"reply": f"Error procesando audio: {e}"}, status=500)
    finally:
        for tmp_f in (raw_path, wav_path):
            if tmp_f and os.path.exists(tmp_f):
                try:
                    os.remove(tmp_f)
                except OSError:
                    pass


def get_active_transcript_path(target_chat_id=None):
    brain_dir = os.path.expanduser("~/.gemini/antigravity/brain")
    if not os.path.exists(brain_dir):
        return ""
    # 0. Si se solicitó un chat específico (ej. el que tiene abierto el celular), usarlo directamente
    if target_chat_id:
        clean_target = clean_convo_id(target_chat_id)
        if clean_target:
            p = os.path.join(brain_dir, clean_target, ".system_generated", "logs", "transcript.jsonl")
            if os.path.exists(p):
                return p
        # NUNCA caer en fallback a otro chat si se pidió un target específico
        return ""

    # 1. Intentar obtener el ID exacto del chat activo via CDP
    try:
        active_id = get_current_antigravity_convo_id()
        if active_id:
            p = os.path.join(brain_dir, active_id, ".system_generated", "logs", "transcript.jsonl")
            if os.path.exists(p):
                return p
    except Exception as e:
        print(f"[TARS Web] Error leyendo id activo via CDP: {e}")

    # 2. Fallback: buscar SOLO entre chats reales del usuario (nunca subagentes ni chats ajenos)
    try:
        user_chats = get_chats_from_disk()
        if user_chats:
            best_id = user_chats[0].get("id")
            if best_id:
                p = os.path.join(brain_dir, best_id, ".system_generated", "logs", "transcript.jsonl")
                if os.path.exists(p):
                    return p
    except Exception as e:
        print(f"[TARS Web] Error buscando transcript activo en chats del usuario: {e}")
    return ""


def get_message_by_step_index(transcript_path, step_index):
    if not transcript_path or not os.path.exists(transcript_path):
        return ""
    try:
        with open(transcript_path, "r", encoding="utf-8", errors="ignore") as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                try:
                    obj = json.loads(line)
                    if obj.get("step_index") == step_index and obj.get("type") == "PLANNER_RESPONSE":
                        content = obj.get("content", "")
                        if content:
                            return content
                except Exception:
                    continue
    except Exception:
        pass
    return ""


def format_spanish_tool_action(t_name, args):
    target_file = str(args.get("TargetFile") or args.get("AbsolutePath") or "").replace('"', "").replace("'", "")
    base_file = os.path.basename(target_file) if target_file else ""
    cmd_line = str(args.get("CommandLine") or "").replace('"', "").replace("'", "").strip()

    if t_name == "view_file":
        return f"[Leyendo] {base_file}" if base_file else "[Leyendo] Archivo del proyecto"
    elif t_name in ("replace_file_content", "multi_replace_file_content"):
        return f"[Editando] {base_file}" if base_file else "[Editando] Código"
    elif t_name == "write_to_file":
        return f"[Creando] {base_file}" if base_file else "[Escribiendo] Archivo"
    elif t_name == "run_command":
        short_cmd = cmd_line.split("&&")[0].strip()[:42] if cmd_line else "comando"
        return f"[Ejecutando] {short_cmd}"
    elif t_name == "list_dir":
        return "[Archivos] Listando directorio"
    elif t_name in ("grep_search", "find_by_name"):
        return "[Búsqueda] Buscando en el código"
    elif t_name in ("search_web", "read_url_content"):
        return "[Web] Consultando información en la web"
    act = str(args.get("toolAction") or args.get("toolSummary") or t_name).replace('"', "").replace("'", "")
    return f"[Herramienta] {act}" if act else "[Herramienta] Ejecutando acción"


def get_latest_transcript_message(target_chat_id=None):
    latest_msg = ""
    latest_idx = 0
    proc_info = {
        "is_processing": False,
        "thought": "",
        "tool_name": "",
        "tool_action": "",
        "tool_detail": "",
        "step_index": 0,
        "steps_count": 0,
        "recent_steps": [],
        "generated_files": []
    }
    transcript_path = get_active_transcript_path(target_chat_id)
    if transcript_path and os.path.exists(transcript_path):
        try:
            with open(transcript_path, "rb") as f:
                f.seek(0, os.SEEK_END)
                size = f.tell()
                read_size = min(size, 1048576)
                f.seek(size - read_size)
                chunk = f.read(read_size).decode("utf-8", errors="ignore")
                lines = chunk.splitlines()
                if read_size < size and len(lines) > 1:
                    lines = lines[1:]
                for line in lines:
                    try:
                        d = json.loads(line)
                        if d.get("type") == "USER_INPUT":
                            proc_info["steps_count"] = 0
                            proc_info["recent_steps"] = []
                            proc_info["generated_files"] = []
                            continue
                        status_val = str(d.get("status", "")).upper()
                        if status_val in ("CANCELED", "CANCELLED", "ERROR"):
                            proc_info["is_processing"] = False
                            continue
                        if d.get("type") == "PLANNER_RESPONSE" and d.get("source") == "MODEL":
                            idx = d.get("step_index", 0)
                            tool_calls = d.get("tool_calls", [])
                            if tool_calls:
                                for tc in tool_calls:
                                    tc_name = tc.get("name", "")
                                    tc_args = tc.get("args", {}) or {}
                                    if tc_name in ("write_to_file", "replace_file_content", "multi_replace_file_content"):
                                        tf = str(tc_args.get("TargetFile") or tc_args.get("AbsolutePath") or "").strip()
                                        if tf and tf not in proc_info["generated_files"]:
                                            proc_info["generated_files"].append(tf)
                            if d.get("content") and not tool_calls:
                                latest_msg = d.get("content")
                                latest_idx = idx
                                proc_info["is_processing"] = False
                            else:
                                proc_info["is_processing"] = True
                                proc_info["step_index"] = idx
                                proc_info["steps_count"] = proc_info.get("steps_count", 0) + 1

                                # Extraer llamadas a herramientas y formatear en español claro
                                if tool_calls:
                                    last_tool = tool_calls[-1]
                                    t_name = last_tool.get("name", "")
                                    args = last_tool.get("args", {})
                                    proc_info["tool_name"] = t_name
                                    spanish_act = format_spanish_tool_action(t_name, args)
                                    proc_info["tool_action"] = spanish_act
                                    raw_act = str(args.get("toolAction") or args.get("toolSummary") or "").replace('"', "").replace("'", "")
                                    proc_info["thought"] = raw_act if raw_act else spanish_act
                                    detail = args.get("CommandLine") or args.get("TargetFile") or args.get("AbsolutePath") or args.get("Query") or ""
                                    if detail:
                                        detail = str(detail).replace('"', "").replace("'", "")
                                        if len(detail) > 130:
                                            detail = detail[:130] + "..."
                                    proc_info["tool_detail"] = detail
                                    if not proc_info["recent_steps"] or proc_info["recent_steps"][-1] != spanish_act:
                                        proc_info["recent_steps"].append(spanish_act)
                                        if len(proc_info["recent_steps"]) > 5:
                                            proc_info["recent_steps"] = proc_info["recent_steps"][-5:]
                                else:
                                    proc_info["tool_name"] = ""
                                    proc_info["tool_action"] = "[Pensando] Analizando y planificando respuesta..."
                                    proc_info["thought"] = "Analizando los próximos pasos..."
                                    proc_info["tool_detail"] = ""
                    except Exception:
                        pass
            if proc_info["is_processing"]:
                try:
                    if LAST_CANCEL_TIMESTAMP >= os.path.getmtime(transcript_path):
                        proc_info["is_processing"] = False
                except Exception:
                    pass
        except Exception as e:
            print(f"[TARS Web] Error leyendo transcript: {e}")
    return latest_idx, latest_msg, proc_info


_REMOTE_PROC_TRACKER = {}

def enrich_remote_sync_data(rem_ip, rem_data):
    if not isinstance(rem_data, dict):
        return rem_data
    p_info = rem_data.get("processing_info") or {}
    is_proc = bool(p_info.get("is_processing"))

    # Regla estricta: NUNCA mandar mensajes ni notificaciones intermedias mientras está procesando
    if is_proc and not rem_data.get("chat_changed"):
        rem_data["has_new"] = False
        rem_data.pop("content", None)
        rem_data.pop("audio_url", None)

    if is_proc:
        tracker = _REMOTE_PROC_TRACKER.setdefault(rem_ip, {"last_step": 0, "steps_count": 0, "recent_steps": []})
        t_name = p_info.get("tool_name", "")
        raw_act = p_info.get("tool_action", "")
        if "recent_steps" not in p_info:
            sp_act = format_spanish_tool_action(t_name, {"toolAction": raw_act, "CommandLine": p_info.get("tool_detail", ""), "TargetFile": p_info.get("tool_detail", "")})
            p_info["tool_action"] = sp_act
            step_idx = p_info.get("step_index", 0)
            if step_idx != tracker["last_step"]:
                tracker["last_step"] = step_idx
                tracker["steps_count"] += 1
            if not tracker["recent_steps"] or tracker["recent_steps"][-1] != sp_act:
                tracker["recent_steps"].append(sp_act)
                if len(tracker["recent_steps"]) > 5:
                    tracker["recent_steps"] = tracker["recent_steps"][-5:]
            p_info["steps_count"] = max(1, tracker["steps_count"])
            p_info["recent_steps"] = list(tracker["recent_steps"])
            rem_data["processing_info"] = p_info
            rem_data["processing_status"] = sp_act
    else:
        _REMOTE_PROC_TRACKER.pop(rem_ip, None)

    # Si la respuesta remota tiene enlaces file:///..., agregarlos a media si no están ya
    if rem_data.get("content") and not is_proc:
        import urllib.parse
        rem_media = list(rem_data.get("media") or [])
        existing_names = {m.get("name") for m in rem_media if isinstance(m, dict)}
        for m_link in re.findall(r'file://(/[^\)\s#"<>`]+)', rem_data["content"]):
            clean_p = urllib.parse.unquote(m_link).split("#")[0].strip()
            fname = os.path.basename(clean_p)
            if fname and fname not in existing_names:
                existing_names.add(fname)
                rem_media.append({
                    "type": "file",
                    "url": f"/api/download?path={urllib.parse.quote(clean_p)}",
                    "name": fname
                })
        rem_data["media"] = rem_media

    rem_data["mobile_voice_muted"] = get_mobile_voice_muted()
    rem_data["active_pc"] = get_active_pc_info()
    return rem_data


def collect_turn_media_and_files(latest_msg, proc_info):
    import urllib.parse
    media = []
    seen_paths = set()
    candidates = []

    # 1. Archivos creados o modificados durante el turno por herramientas de Antigravity
    for gf in (proc_info.get("generated_files") or []):
        if gf:
            candidates.append(gf)

    # 2. Links file:///... dentro del mensaje Markdown
    if latest_msg:
        for m in re.findall(r'file://(/[^\)\s#"<>`]+)', latest_msg):
            candidates.append(urllib.parse.unquote(m))
        # 3. Rutas absolutas directas mencionadas en el mensaje
        for m in re.findall(r'((?:/home|/tmp|/var|/opt|/mnt|/media)/[\w\-./]+\.[a-zA-Z0-9]{1,8})', latest_msg):
            candidates.append(m)

    for raw_p in candidates:
        clean_p = raw_p.split("#")[0].strip()
        if not clean_p or clean_p in seen_paths:
            continue
        if not os.path.isfile(clean_p):
            continue
        seen_paths.add(clean_p)
        fname = os.path.basename(clean_p)
        ext = os.path.splitext(fname)[1].lower()
        if ext in _ALLOWED_CONVO_MEDIA_EXTS:
            _register_referenced_media_path(clean_p)

        if ext in _CONVO_IMAGE_EXTS:
            try:
                resolved_p = Path(clean_p).resolve(strict=True)
                if _is_sensitive_download_path(resolved_p):
                    continue
            except OSError:
                continue
            safe_img_name = _sanitize_download_filename(fname)
            dest = os.path.join(MEDIA_DIR, safe_img_name)
            copied = os.path.exists(dest)
            if not copied:
                try:
                    if os.path.realpath(str(resolved_p)) != os.path.realpath(dest):
                        shutil.copy2(str(resolved_p), dest)
                    copied = os.path.exists(dest)
                except Exception:
                    copied = False
            if copied:
                media.append({"type": "image", "url": f"/media/{urllib.parse.quote(safe_img_name)}", "name": fname})
            else:
                media.append({
                    "type": "image",
                    "url": f"/api/download?path={urllib.parse.quote(clean_p)}&inline=1",
                    "download_url": f"/api/download?path={urllib.parse.quote(clean_p)}",
                    "name": fname
                })
        elif ext in _CONVO_VIDEO_EXTS:
            media.append({
                "type": "video",
                "url": f"/api/download?path={urllib.parse.quote(clean_p)}&inline=1",
                "download_url": f"/api/download?path={urllib.parse.quote(clean_p)}",
                "name": fname
            })
        elif ext in _CONVO_AUDIO_EXTS:
            media.append({
                "type": "audio",
                "url": f"/api/download?path={urllib.parse.quote(clean_p)}&inline=1",
                "download_url": f"/api/download?path={urllib.parse.quote(clean_p)}",
                "name": fname
            })
        else:
            dl_url = f"/api/download?path={urllib.parse.quote(clean_p)}"
            media.append({"type": "file", "url": dl_url, "name": fname})

    return media


async def handle_download(request):
    import urllib.parse
    raw_path = request.query.get("path", "").strip()
    if not raw_path:
        return web.json_response({"error": "Ruta vacia"}, status=400)

    clean_path = urllib.parse.unquote(raw_path)
    if clean_path.startswith("file://"):
        clean_path = clean_path.replace("file://", "", 1)
    clean_path = clean_path.split("#")[0].strip()

    if not clean_path or "\x00" in clean_path:
        return web.json_response({"error": "Ruta invalida"}, status=400)
    if not os.path.isabs(clean_path) or ".." in Path(clean_path).parts:
        return web.json_response({"error": "Acceso denegado: ruta invalida"}, status=403)

    inline_req = request.query.get("inline", "").strip().lower() in ("1", "true", "yes")

    # 0. Validar estrictamente que la ruta resuelta este dentro de directorios permitidos
    # o sea un archivo multimedia referenciado en conversaciones activas de Antigravity
    if os.path.exists(clean_path):
        try:
            resolved = Path(clean_path).resolve(strict=True)
        except OSError:
            return web.json_response({"error": "Ruta invalida"}, status=400)

        if not resolved.is_file():
            return web.json_response({"error": "Descarga de directorios o archivos especiales deshabilitada por seguridad"}, status=403)

        if _is_sensitive_download_path(resolved):
            return web.json_response({"error": "Acceso denegado: ruta protegida"}, status=403)

        allowed_roots = _get_allowed_download_roots()
        in_allowed_root = any(resolved == root or root in resolved.parents for root in allowed_roots)
        is_convo_media = False if in_allowed_root else await asyncio.to_thread(_is_allowed_antigravity_media, resolved)
        if not in_allowed_root and not is_convo_media:
            return web.json_response({"error": "Acceso denegado: ruta fuera de directorios permitidos"}, status=403)

        safe_fname = _sanitize_download_filename(resolved.name)
        encoded_fname = _url_quote(safe_fname)
        ext = resolved.suffix.lower()
        if inline_req and ext in _ALLOWED_CONVO_MEDIA_EXTS:
            guessed_mime = mimetypes.guess_type(str(resolved))[0] or "application/octet-stream"
            return web.FileResponse(
                str(resolved),
                headers={
                    "Content-Disposition": f"inline; filename=\"{safe_fname}\"; filename*=UTF-8''{encoded_fname}",
                    "Content-Type": guessed_mime,
                    "X-Content-Type-Options": "nosniff",
                    "Cache-Control": "private, max-age=300"
                }
            )

        return web.FileResponse(
            str(resolved),
            headers={
                "Content-Disposition": f"attachment; filename=\"{safe_fname}\"; filename*=UTF-8''{encoded_fname}",
                "Content-Type": "application/octet-stream",
                "X-Content-Type-Options": "nosniff",
                "Cache-Control": "no-cache, no-store, must-revalidate",
                "Pragma": "no-cache",
                "Expires": "0"
            }
        )

    # 1. Si esta activa una PC remota autorizada en Tailscale, proxear con TLS verificado y token
    if is_remote_pc_active():
        rem_ip = get_active_pc_ip()
        if not _is_allowed_remote_host(rem_ip):
            return web.json_response({"error": "Host remoto no autorizado"}, status=403)
        safe_fname = _sanitize_download_filename(os.path.basename(clean_path.rstrip("/")) or "archivo")
        encoded_fname = _url_quote(safe_fname)
        rem_url = f"https://{rem_ip}:8443/api/download?path={urllib.parse.quote(clean_path)}"
        fallback_media_url = f"https://{rem_ip}:8443/media/{urllib.parse.quote(safe_fname)}"
        def _fetch_rem_file():
            ctx = _create_verified_ssl_context()
            hdrs = {"Authorization": f"Bearer {get_auth_token()}"}
            try:
                req = urllib.request.Request(rem_url, headers=hdrs, method="GET")
                with urllib.request.urlopen(req, context=ctx, timeout=25) as resp:
                    return resp.read(), resp.headers.get("Content-Type", "application/octet-stream")
            except Exception:
                req2 = urllib.request.Request(fallback_media_url, headers=hdrs, method="GET")
                with urllib.request.urlopen(req2, context=ctx, timeout=25) as resp2:
                    return resp2.read(), resp2.headers.get("Content-Type", "application/octet-stream")
        try:
            body, ctype = await asyncio.to_thread(_fetch_rem_file)
            return web.Response(
                body=body,
                content_type="application/octet-stream",
                headers={
                    "Content-Disposition": f"attachment; filename=\"{safe_fname}\"; filename*=UTF-8''{encoded_fname}",
                    "Cache-Control": "no-cache, no-store, must-revalidate",
                    "Pragma": "no-cache",
                    "Expires": "0"
                }
            )
        except Exception as e:
            return web.json_response({"error": f"No se pudo descargar de PC remota: {e}"}, status=404)

    return web.json_response({"error": "Archivo no encontrado"}, status=404)


async def handle_download_app(request):
    """
    Sirve directamente el APK oficial de TARS Assistant para Android.
    Prioriza el archivo local y si no existe lo descarga de GitHub releases.
    """
    apk_cache_path = os.path.join(DEFAULT_CONFIG_DIR, "TARS-Assistant.apk")
    apk_candidates = [
        os.path.join(STATIC_DIR, "TARS-Assistant.apk"),
        os.path.join(os.path.dirname(os.path.abspath(__file__)), "web", "static", "TARS-Assistant.apk"),
        os.path.join(BASE_DIR, "web", "static", "TARS-Assistant.apk"),
        apk_cache_path,
        "/tmp/TARS-Assistant.apk"
    ]
    apk_path = None
    for cand in apk_candidates:
        if os.path.isfile(cand) and os.path.getsize(cand) > 1000000:
            apk_path = cand
            break

    if not apk_path:
        github_url = "https://github.com/santiagopradorodriguez/TARS--AI/releases/latest/download/TARS-Assistant.apk"
        def _fetch_github_apk():
            tmp_target = f"{apk_cache_path}.{os.getpid()}.{threading.get_ident()}.tmp"
            try:
                req = urllib.request.Request(github_url, headers={"User-Agent": "TARS-Server/1.0"})
                with urllib.request.urlopen(req, timeout=30) as resp:
                    data = resp.read()
                if not data or len(data) <= 1000000:
                    return None
                os.makedirs(os.path.dirname(apk_cache_path), exist_ok=True)
                with open(tmp_target, "wb") as out_f:
                    out_f.write(data)
                os.replace(tmp_target, apk_cache_path)
                return apk_cache_path if os.path.isfile(apk_cache_path) else None
            except Exception as e:
                print(f"[TARS Web] Error descargando APK de GitHub: {e}")
                try:
                    if os.path.exists(tmp_target):
                        os.remove(tmp_target)
                except OSError:
                    pass
                return None
        apk_path = await asyncio.to_thread(_fetch_github_apk)

    if apk_path and os.path.exists(apk_path):
        return web.FileResponse(
            apk_path,
            headers={
                "Content-Type": "application/vnd.android.package-archive",
                "Content-Disposition": 'attachment; filename="TARS-Assistant.apk"',
                "Cache-Control": "no-cache, no-store, must-revalidate",
                "Pragma": "no-cache",
                "Expires": "0"
            }
        )
    return web.json_response({"error": "APK no disponible en este momento"}, status=404)


LAST_KNOWN_IDE_CHAT = ""

async def handle_sync(request):
    global LAST_KNOWN_IDE_CHAT
    try:
        last_idx = int(request.query.get("last_index", 0) or 0)
    except (ValueError, TypeError):
        last_idx = 0
    raw_client_chat = request.query.get("chat_id", "").strip()
    client_chat_id = clean_convo_id(raw_client_chat) if raw_client_chat else ""
    media = []

    if is_remote_pc_active():
        import urllib.parse
        rem_ip = get_active_pc_ip()
        qs = f"/api/sync?last_index={last_idx}&chat_id={urllib.parse.quote(client_chat_id)}"
        rem_data = await asyncio.to_thread(remote_api_request, rem_ip, qs, "GET", None, 2.5)
        if isinstance(rem_data, dict) and not rem_data.get("_proxy_error"):
            rem_data = enrich_remote_sync_data(rem_ip, rem_data)
            if rem_data.get("has_new"):
                if rem_data.get("audio_url"):
                    await asyncio.to_thread(ensure_remote_media_cached, rem_ip, rem_data["audio_url"])
                for m in (rem_data.get("media") or []):
                    if isinstance(m, dict) and m.get("url") and m.get("url", "").startswith("/media/"):
                        await asyncio.to_thread(ensure_remote_media_cached, rem_ip, m["url"])
            return web.json_response(rem_data)
        # Si falló la PC remota, remote_api_request ya la marcó inalcanzable.
        # Caemos de inmediato a la sincronización de la PC local sin colgar al cliente.

    # Cerebro OpenCode: /api/sync lee el estado del puente por chat (M3).
    # Ojo: aca se usa el id crudo del cliente, no pasamos por clean_convo_id,
    # porque los ids de chats de OpenCode no existen en el brain de Antigravity
    # y esa funcion los volveria vacios desalineando el registro entregado.
    # Con la coexistencia de cerebros, manda el chat pedido: si es de OpenCode
    # se vuelve por el puente aunque el tray este en antigravity.
    cerebro_sync = cerebro_para_chat(raw_client_chat.split("?")[0].strip()) if raw_client_chat else get_cerebro()
    if cerebro_sync == "opencode":
        return await sincronizar_desde_puente(last_idx, raw_client_chat.split("?")[0].strip())

    active_id, current_model, permissions_preset, antigravity_interactive = await asyncio.to_thread(
        get_antigravity_sync_snapshot, client_chat_id
    )

    # Detectar si el usuario en la PC cambio deliberadamente de chat en la ventana de Antigravity
    chat_changed = False
    if active_id and LAST_KNOWN_IDE_CHAT and active_id != LAST_KNOWN_IDE_CHAT:
        if client_chat_id and active_id != client_chat_id:
            chat_changed = True

    if active_id:
        LAST_KNOWN_IDE_CHAT = active_id

    # Si el cliente tiene un chat activo especifico, evaluar ESTRICTAMENTE ese chat (evita mezclar chats)
    target_chat = active_id if chat_changed else (client_chat_id or active_id)
    eval_chat = target_chat
    return_chat_id = target_chat

    latest_idx, latest_msg, proc_info = await asyncio.to_thread(get_latest_transcript_message, eval_chat)

    if chat_changed or (not proc_info.get("is_processing") and latest_idx > last_idx and latest_msg):
        # Extraer imágenes y archivos generados o linkeados en la respuesta
        media = await asyncio.to_thread(collect_turn_media_and_files, latest_msg, proc_info)

        # Generar TTS de forma completamente ASINCRONA para respuesta instantanea (<20ms)
        audio_url = None
        if not chat_changed and latest_msg:
            clean_text = extract_conversational_speech(latest_msg)
            if clean_text in TTS_CACHE:
                cached = TTS_CACHE[clean_text]
                if cached and os.path.exists(os.path.join(MEDIA_DIR, os.path.basename(cached))):
                    audio_url = cached

            if not audio_url:
                if not get_mobile_voice_muted():
                    # Lanzar generacion en background para que este lista cuando el navegador la solicite
                    asyncio.create_task(generate_tts_file(latest_msg))
                # Siempre proveer URL on-demand para el boton o reproduccion
                audio_url = f"/api/tts?step={latest_idx}&chat_id={return_chat_id}"

        return web.json_response({
            "has_new": True,
            "step_index": latest_idx,
            "content": latest_msg,
            "media": media,
            "audio_url": audio_url,
            "chat_id": return_chat_id,
            "current_model": current_model,
            "chat_changed": chat_changed,
            "processing_info": proc_info,
            "processing_status": proc_info.get("tool_action", "") if proc_info.get("is_processing") else "",
            "pc_audio_muted": get_pc_sound_muted(),
            "mobile_voice_muted": get_mobile_voice_muted(),
            "tars_mode": get_tars_mode(),
            "local_mode": get_connection_mode(),
            "active_pc": get_active_pc_info(),
            "permissions_preset": permissions_preset,
            "antigravity_interactive": antigravity_interactive,
            "freefall_drive_enabled": get_freefall_drive_state().get("drive_enabled", False)
        })

    return web.json_response({
        "has_new": False,
        "step_index": latest_idx,
        "chat_id": return_chat_id,
        "current_model": current_model,
        "chat_changed": False,
        "processing_info": proc_info,
        "processing_status": proc_info.get("tool_action", "") if proc_info.get("is_processing") else "",
        "pc_audio_muted": get_pc_sound_muted(),
        "mobile_voice_muted": get_mobile_voice_muted(),
        "tars_mode": get_tars_mode(),
        "local_mode": get_connection_mode(),
        "active_pc": get_active_pc_info(),
        "permissions_preset": permissions_preset,
        "antigravity_interactive": antigravity_interactive,
        "freefall_drive_enabled": get_freefall_drive_state().get("drive_enabled", False)
    })


async def handle_tts(request):
    step_str = request.query.get("step", "")
    chat_id = clean_convo_id(request.query.get("chat_id", ""))
    text = request.query.get("text", "")

    # Turnos de chats con OpenCode: el texto vive en el registro del puente,
    # no en el transcript de Antigravity (M3). El registro se guarda con el id
    # crudo que manda el cliente, igual que en /api/sync.
    if not text and step_str:
        try:
            registro_ids = []
            crudo = request.query.get("chat_id", "").strip()
            if crudo:
                registro_ids.append(crudo)
                try:
                    registro_ids.append(urllib.parse.unquote(crudo))
                except Exception:
                    pass
            if chat_id:
                registro_ids.append(chat_id)
            for rid in registro_ids:
                texto_puente = leer_texto_tts_puente(rid, int(step_str))
                if texto_puente:
                    text = texto_puente
                    break
        except Exception:
            pass

    if not text and step_str:
        try:
            step_idx = int(step_str)
            def _load_step_msg():
                t_path = get_active_transcript_path(chat_id)
                if t_path and os.path.exists(t_path):
                    return get_message_by_step_index(t_path, step_idx)
                return ""
            msg = await asyncio.to_thread(_load_step_msg)
            if msg:
                text = msg
        except Exception as e:
            print(f"[TARS Web] Error recuperando texto para TTS en step {step_str}: {e}")

    if not text:
        _, latest_msg, _ = await asyncio.to_thread(get_latest_transcript_message, chat_id)
        text = latest_msg

    if not text:
        return web.Response(status=404, text="No hay texto disponible para TTS")

    audio_url = await generate_tts_file(text)
    if not audio_url:
        return web.Response(status=500, text="Error generando audio TTS")

    fname = os.path.basename(audio_url)
    fpath = os.path.join(MEDIA_DIR, fname)
    if os.path.exists(fpath):
        return web.FileResponse(fpath, headers={
            "Content-Type": "audio/mpeg",
            "Cache-Control": "public, max-age=86400"
        })
    return web.HTTPFound(audio_url)


def get_chat_history(convo_id, limit=10):
    convo_id = clean_convo_id(convo_id)
    if not convo_id:
        return {"chat_id": "", "messages": [], "last_step_index": 0}

    brain_dir = os.path.expanduser("~/.gemini/antigravity/brain")
    transcript_path = os.path.join(brain_dir, convo_id, ".system_generated", "logs", "transcript.jsonl")
    if not os.path.exists(transcript_path):
        return {"chat_id": convo_id, "messages": [], "last_step_index": 0}

    lines = []
    try:
        with open(transcript_path, "rb") as f:
            f.seek(0, os.SEEK_END)
            size = f.tell()
            read_size = min(size, 2097152)  # Leer hasta los ultimos 2 MB
            f.seek(size - read_size)
            chunk = f.read(read_size).decode("utf-8", errors="ignore")
            all_lines = chunk.splitlines()
            if read_size < size and len(all_lines) > 1:
                lines = all_lines[1:]
            else:
                lines = all_lines
    except Exception as e:
        print(f"[TARS Web] Error leyendo transcript para historial ({convo_id}): {e}")
        return {"chat_id": convo_id, "messages": [], "last_step_index": 0}

    turns = []
    for line in lines:
        try:
            step = json.loads(line)
            stype = step.get("type")
            source = step.get("source")
            content = step.get("content", "")

            if stype == "USER_INPUT" and source == "USER_EXPLICIT":
                match = re.search(r"<USER_REQUEST>\s*(.*?)\s*</USER_REQUEST>", content, re.DOTALL)
                clean_text = match.group(1).strip() if match else content.strip()
                if clean_text and not clean_text.startswith("{{ CHECKPOINT"):
                    turns.append({
                        "role": "user",
                        "content": clean_text,
                        "step_index": step.get("step_index", 0)
                    })

            elif stype == "PLANNER_RESPONSE" and source == "MODEL":
                tool_calls = step.get("tool_calls", [])
                if content and not tool_calls:
                    media = collect_turn_media_and_files(content, {})
                    turns.append({
                        "role": "assistant",
                        "content": content.strip(),
                        "media": media,
                        "step_index": step.get("step_index", 0)
                    })
        except Exception:
            pass

    recent = turns[-limit:] if len(turns) > limit else turns
    last_idx = recent[-1]["step_index"] if recent else 0
    return {
        "chat_id": convo_id,
        "messages": recent,
        "last_step_index": last_idx
    }


async def handle_chat_history(request):
    chat_id = request.query.get("chat_id", "").strip()
    pc_id = request.query.get("pc_id", "").strip()
    try:
        limit = int(request.query.get("limit", 10))
    except Exception:
        limit = 10

    cache_dir = os.path.join(DEFAULT_CONFIG_DIR, "remote_history_cache")
    os.makedirs(cache_dir, exist_ok=True)
    safe_cache_id = re.sub(r"[^a-zA-Z0-9._-]", "_", chat_id).strip(".") if chat_id else ""
    cache_file = os.path.join(cache_dir, f"{safe_cache_id}.json") if safe_cache_id else ""

    target_remote_ip = ""
    my_ts = get_tailscale_ip()
    my_loc = get_local_ip()
    if pc_id and pc_id not in ("local", "127.0.0.1", "localhost", my_ts, my_loc):
        target_remote_ip = pc_id
    elif is_remote_pc_active():
        target_remote_ip = get_active_pc_ip()

    if target_remote_ip:
        import urllib.parse
        qs = f"/api/chat_history?chat_id={urllib.parse.quote(chat_id)}&limit={limit}"
        rem_data = await asyncio.to_thread(remote_api_request, target_remote_ip, qs, "GET", None, 5.0)
        if isinstance(rem_data, dict) and not rem_data.get("_proxy_error"):
            for msg in rem_data.get("messages", []):
                for m in (msg.get("media") or []):
                    if isinstance(m, dict) and m.get("url") and m.get("url", "").startswith("/media/"):
                        await asyncio.to_thread(ensure_remote_media_cached, target_remote_ip, m["url"])
            if cache_file and rem_data.get("messages"):
                try:
                    with open(cache_file, "w") as f:
                        json.dump(rem_data, f)
                except Exception:
                    pass
            return web.json_response(rem_data)

        # Si la consulta remota fallo o la PC esta apagada, devolver historial en cache si existe
        if cache_file and os.path.exists(cache_file):
            try:
                with open(cache_file, "r") as f:
                    cached_data = json.load(f)
                    cached_data["cached_offline"] = True
                    return web.json_response(cached_data)
            except Exception:
                pass

    # Historial de chats con sesion de OpenCode: sale del puente, no del
    # transcript de Antigravity (M3). Lectura pura: si el chat no esta mapeado
    # no se crea sesion nueva, cae al camino de Antigravity.
    if chat_id and chat_id in chats_opencode_mapeados():
        # Ventana amplia: en OpenCode la conversacion completa es lo que se ve
        # en el historial de la sesion, no el recorte de 10 de Antigravity.
        data = await asyncio.to_thread(historial_desde_puente, chat_id, max(limit, 100))
        return web.json_response(data)

    if not chat_id:
        active_id = await asyncio.to_thread(get_current_antigravity_convo_id) or ""
        chat_id = active_id

    data = await asyncio.to_thread(get_chat_history, chat_id, limit)
    return web.json_response(data)


TARS_STATE_FILE = os.path.join(DEFAULT_CONFIG_DIR, "tars_state.json")
_TARS_STATE_LOCK = threading.Lock()

def _read_tars_state():
    try:
        if os.path.exists(TARS_STATE_FILE):
            with open(TARS_STATE_FILE, "r", encoding="utf-8") as f:
                data = json.load(f)
                return data if isinstance(data, dict) else {}
    except Exception:
        pass
    return {}

def _write_tars_state(updates):
    try:
        with _TARS_STATE_LOCK:
            data = _read_tars_state()
            data.update(updates)
            _write_json_atomic(TARS_STATE_FILE, data, mode=0o600)
        return True
    except Exception as e:
        print(f"[TARS Web] Error guardando estado TARS: {e}")
        return False


# ---------------------------------------------------------------------------
# OpenCode como cerebro de TARS (M3)
# ---------------------------------------------------------------------------
# TARS es un cliente mas de OpenCode: los turnos del celular con cerebro
# opencode viajan por el puente (integraciones/opencode_bridge.py) y sus
# respuestas se siguen por el hilo de eventos del puente, nunca en un hilo
# pegado al request HTTP. El ciclot de /api/sync y el watcher de push leen el
# estado en memoria del puente y entregan la respuesta al quedar en idle.

PUENTE_OPENCODE = None
PUENTE_OPENCODE_LOCK = threading.Lock()
PUENTE_ULTIMO_INTENTO = 0.0

AGENTE_TARS = "tars"

# Registros en memoria del proceso, uno por chat del celular
OPENCODE_ENTREGADOS = {}    # chat_id -> assistant_message_id ya entregado
OPENCODE_ULTIMO_IDX = {}    # chat_id -> ultimo step_index entregado
TTS_TEXTOS_PUENTE = {}      # chat_id -> {step_index: texto del turno}
PUSH_ENTREGADOS_PUENTE = {} # chat_id -> assistant_message_id ya notificado por push

def get_cerebro():
    """Cerebro activo para los chats del celular: opencode o antigravity."""
    try:
        # Cerebro por defecto: Antigravity 2.0. OpenCode solo si el usuario lo pide explicitamente.
        val = str((_read_tars_state() or {}).get("cerebro") or "").strip().lower()
    except Exception:
        val = ""
    return val if val in ("opencode", "antigravity") else "antigravity"

def set_cerebro(valor):
    """Guarda la eleccion de cerebro en tars_state.json."""
    if valor not in ("opencode", "antigravity"):
        return False
    return _write_tars_state({"cerebro": valor})

# Chats de voz por defecto: siguen la eleccion global del tray para que el
# selector de cerebro siga mandando en la voz de PCs, celular y F12.
CHATS_VOZ_GLOBALES = ("voz_pc", "tars_celular")

def cerebro_para_chat(chat_id, por_defecto=None):
    """
    Cerebro del chat pedido, para poder usar los dos a la vez.

    Los chats con sesion de OpenCode (mapeados en opencode_sessions.json o con
    sessionID como id) viajan por el puente aunque el tray este en antigravity.
    Los demas van a Antigravity. Sin chat explicito (o con un chat de voz por
    defecto) manda la eleccion global, que es lo que maneja el selector.
    """
    if por_defecto is None:
        por_defecto = get_cerebro()
    cid = str(chat_id or "").split("?")[0].strip()
    if not cid or cid in CHATS_VOZ_GLOBALES:
        return por_defecto
    try:
        if cid in chats_opencode_mapeados():
            return "opencode"
    except Exception:
        pass
    if cid.startswith("ses_"):
        # id crudo de sesion de OpenCode: switch_chat todavia no escribio el mapa
        return "opencode"
    return "antigravity"

def get_puente_opencode():
    """Singleton del puente con OpenCode, con import perezoso y reintento corto."""
    global PUENTE_OPENCODE, PUENTE_ULTIMO_INTENTO
    if PUENTE_OPENCODE is not None:
        return PUENTE_OPENCODE
    if time.time() - PUENTE_ULTIMO_INTENTO < 5.0:
        return None
    with PUENTE_OPENCODE_LOCK:
        if PUENTE_OPENCODE is not None:
            return PUENTE_OPENCODE
        if time.time() - PUENTE_ULTIMO_INTENTO < 5.0:
            return None
        PUENTE_ULTIMO_INTENTO = time.time()
        try:
            from integraciones.opencode_bridge import PuenteOpenCode
            puente = PuenteOpenCode(agente_por_defecto=AGENTE_TARS)
            PUENTE_OPENCODE = puente
            print(f"[TARS Web] Puente OpenCode listo (sesiones activas: {len(puente.sesiones_activas())})")
            return PUENTE_OPENCODE
        except Exception as e:
            print(f"[TARS Web] Puente OpenCode no disponible ahora ({e}); reintento en breve.")
            return None

def chats_opencode_mapeados():
    """Lee el mapa persistido chat_id de TARS -> sesion de OpenCode. Solo lectura."""
    try:
        from integraciones.opencode_bridge import ruta_mapa_sesiones
        with open(ruta_mapa_sesiones(), "r") as f:
            datos = json.load(f)
        chats = datos.get("chats") or {}
        return chats if isinstance(chats, dict) else {}
    except Exception:
        return {}

def elegir_chat_opencode(client_chat_id):
    """
    Resuelve sobre que chat de TARS hay que mirar el estado de OpenCode.

    Con chat del cliente mapeado, ese; con chat nuevo sin sesion todavia,
    vacio (la lectura nunca crea nada); sin chat, el mas recientemente
    actualizado del mapa.
    """
    mapa = chats_opencode_mapeados()
    if client_chat_id:
        return client_chat_id if client_chat_id in mapa else ""
    mejor = ""
    mejor_orden = 0
    for cid, entrada in mapa.items():
        orden = int(entrada.get("actualizado") or 0)
        if orden >= mejor_orden:
            mejor, mejor_orden = cid, orden
    return mejor

def sesiones_opencode_listadas(limite=14):
    """
    Sesiones vivas de OpenCode para el selector de chats.

    Solo sesiones raiz con actividad (tokens o costo), para no ofrecer
    conchas vacias. Lectura pura: no crea ni vincula nada. Las ya mapeadas
    se saltan: esas salen del mapa con su chat_id de TARS.
    """
    puente = get_puente_opencode()
    if puente is None:
        return []
    try:
        sesiones = puente.listar_sesiones(limite=limite, solo_raices=True)
    except Exception as e:
        print(f"[TARS Web] Error listando sesiones de OpenCode: {e}")
        return []
    salida = []
    for sesion in sesiones:
        sid = str(sesion.get("session_id") or "")
        if not sid or not sid.startswith("ses_"):
            continue
        if sesion.get("chat_id"):
            continue
        tokens = sesion.get("tokens") or {}
        total = int(tokens.get("input") or 0) + int(tokens.get("output") or 0)
        costo = float(sesion.get("costo") or 0)
        if total <= 0 and costo <= 0:
            continue
        salida.append({
            "session_id": sid,
            "titulo": str(sesion.get("titulo") or "Chat OpenCode"),
            "actualizada": int(sesion.get("actualizada") or 0)
        })
    salida.sort(key=lambda s: s["actualizada"], reverse=True)
    return salida

def _proc_info_vacia():
    return {
        "is_processing": False,
        "thought": "",
        "tool_name": "",
        "tool_action": "",
        "tool_detail": "",
        "step_index": 0,
        "steps_count": 0,
        "recent_steps": [],
        "generated_files": []
    }

def _proc_info_opencode(estado):
    """Estado del puente convertido a la forma processing_info que espera la app."""
    info = _proc_info_vacia()
    info["is_processing"] = bool(estado.get("is_processing"))
    info["tool_name"] = str(estado.get("tool_name") or "")
    accion = str(estado.get("tool_action") or "")
    if info["is_processing"] and not accion:
        accion = "[Pensando] Analizando y planificando respuesta..."
    info["tool_action"] = accion
    detalle = str(estado.get("tool_detail") or "")
    if len(detalle) > 130:
        detalle = detalle[:130] + "..."
    info["tool_detail"] = detalle
    info["thought"] = str(estado.get("thought") or ("Analizando los próximos pasos..." if info["is_processing"] else ""))
    info["recent_steps"] = list(estado.get("recent_steps") or [])[-5:]
    info["generated_files"] = list(estado.get("generated_files") or [])[:8]
    return info

def leer_turno_puente(client_chat_id):
    """
    Estado del chat para /api/sync cuando el cerebro activo es OpenCode.

    Devuelve {"estado": estado_del_puente, "processing_info": proc_info} o
    None si el chat no tiene sesion asociada. Lectura pura: no crea sesiones.
    """
    chat_objetivo = elegir_chat_opencode(str(client_chat_id or ""))
    if not chat_objetivo:
        return None
    puente = get_puente_opencode()
    if puente is None:
        return None
    estado = puente.estado_chat(chat_objetivo)
    if estado is None:
        return None
    return {"estado": estado, "processing_info": _proc_info_opencode(estado), "chat_resuelto": chat_objetivo}

def leer_texto_tts_puente(chat_id, step_idx):
    """Texto guardado del turno entregado, para /api/tts sin transcript de IDE."""
    registros = TTS_TEXTOS_PUENTE.get(chat_id)
    if not registros or not step_idx:
        return ""
    texto = registros.get(step_idx)
    if not texto and isinstance(step_idx, str):
        try:
            texto = registros.get(int(step_idx))
        except Exception:
            texto = None
    return texto or ""

def historial_desde_puente(chat_id, limite=10):
    """Historial de un chat mapeado en el formato que espera la app."""
    puente = get_puente_opencode()
    if puente is None:
        return {"chat_id": chat_id, "messages": [], "last_step_index": 0}
    try:
        entradas = puente.historial_chat(chat_id, limite=limite)
    except Exception as e:
        print(f"[TARS Web] Error pidiendo historial OpenCode ({chat_id}): {e}")
        entradas = []
    mensajes = []
    idx = 0
    for entrada in entradas:
        texto = str(entrada.get("texto") or "").strip()
        if not texto:
            continue
        idx += 1
        es_tars = str(entrada.get("rol") or "") == "tars"
        media = collect_turn_media_and_files(texto, {}) if es_tars else []
        mensajes.append({
            "role": "assistant" if es_tars else "user",
            "content": texto,
            "media": media,
            "step_index": idx,
        })
    return {"chat_id": chat_id, "messages": mensajes, "last_step_index": idx}

def cancelar_puente_todos():
    """Interrumpe los turnos corriendo de los chats mapeados con OpenCode."""
    puente = get_puente_opencode()
    if puente is None:
        return {"success": False, "error": "El servicio de OpenCode no esta accesible.", "cancelled": []}
    cancelados = []
    detalle = []
    for chat_id in list(chats_opencode_mapeados().keys()):
        try:
            estado = puente.estado_chat(chat_id)
            if estado and estado.get("is_processing"):
                res = puente.cancelar_chat(chat_id)
                if res.get("ok"):
                    cancelados.append(chat_id)
                    detalle.append({"chat_id": chat_id, "interrupted": bool(res.get("interrupted"))})
                else:
                    detalle.append({"chat_id": chat_id, "error": "No se interrumpio."})
        except Exception as e:
            detalle.append({"chat_id": chat_id, "error": str(e)[:120]})
    return {"success": True, "cancelled": cancelados, "detalle": detalle, "cerebro": "opencode"}

# ---------------------------------------------------------------------------
# M4: cerebro y modelos seleccionables
# ---------------------------------------------------------------------------

def modelos_desde_puente():
    """Lista de modelos de OpenCode en la forma que espera el modal de la app."""
    resultado = {"cerebro": "opencode", "current_model": "", "models": []}
    puente = get_puente_opencode()
    if puente is None:
        resultado["error"] = "El servicio de OpenCode no esta accesible."
        return resultado
    activo_id = ""
    proveedor_activo = ""
    variante_activa = ""
    chat_reciente = elegir_chat_opencode(None)
    if chat_reciente:
        try:
            estado = puente.estado_chat(chat_reciente)
            modelo = (estado or {}).get("model")
            if isinstance(modelo, dict):
                activo_id = str(modelo.get("id") or "")
                proveedor_activo = str(modelo.get("providerID") or "")
                variante_activa = str(modelo.get("variant") or "")
        except Exception:
            activo_id = ""
    try:
        crudos = puente.listar_modelos()
    except Exception as e:
        print(f"[TARS Web] Error listando modelos OpenCode: {e}")
        crudos = []
    modelos = []
    for crudo in crudos:
        mid = str(crudo.get("id") or "")
        if not mid:
            continue
        variantes = [str(v) for v in (crudo.get("variantes") or [])]
        es_activo = mid == activo_id and (not proveedor_activo or str(crudo.get("proveedor") or "") == proveedor_activo)
        modelos.append({
            "id": mid,
            "provider": str(crudo.get("proveedor") or ""),
            "name": str(crudo.get("nombre") or mid),
            "model_name": mid,
            "effort": variante_activa if es_activo else "",
            "has_effort": bool(variantes),
            "badge": "" if crudo.get("habilitado", True) else "No habilitado",
            "disabled": not crudo.get("habilitado", True),
            "active": es_activo,
            "variants": variantes
        })
    if activo_id:
        for m in modelos:
            if m["id"] == activo_id:
                m["active"] = True
    resultado["current_model"] = activo_id
    resultado["models"] = modelos
    if not modelos:
        resultado.setdefault("error", "No hay modelos habilitados de OpenCode.")
    return resultado

def aplicar_modelo_puente(modelo_id, variante=None, proveedor=None, chat_id=None):
    """Aplica un modelo de OpenCode al chat activo. Cambio explicito, no automatico (M4)."""
    if not modelo_id:
        return {"success": False, "error": "Falta el id del modelo."}
    puente = get_puente_opencode()
    if puente is None:
        return {"success": False, "error": "El servicio de OpenCode no esta accesible."}
    chat_objetivo = chat_id or elegir_chat_opencode(None) or "tars_celular"
    try:
        res = puente.aplicar_modelo_chat(chat_objetivo, modelo_id, proveedor=proveedor, variante=variante)
    except Exception as e:
        return {"success": False, "error": str(e)[:200], "cerebro": "opencode"}
    if not res.get("ok"):
        return {"success": False, "error": str(res.get("mensaje") or "No se pudo aplicar el modelo."), "cerebro": "opencode"}
    activo = res.get("modelo_activo") or {}
    return {
        "success": True,
        "cerebro": "opencode",
        "chat_id": chat_objetivo,
        "current_model": str(activo.get("id") or modelo_id),
        "model_id": str(activo.get("id") or modelo_id),
        "provider": str(activo.get("providerID") or proveedor or "")
    }

async def handle_get_cerebro(request):
    puente = await asyncio.to_thread(get_puente_opencode)
    disponible = {"opencode": puente is not None, "antigravity": True}
    return web.json_response({
        "success": True,
        "cerebro": get_cerebro(),
        "disponible": disponible
    })

async def handle_set_cerebro(request):
    global LAST_KNOWN_IDE_CHAT
    try:
        body = await request.json()
        destino = str(body.get("cerebro") or "").strip().lower()
        if destino not in ("opencode", "antigravity"):
            return web.json_response({"success": False, "error": "Cerebro invalido: use opencode o antigravity."}, status=400)
        if destino == "opencode" and (await asyncio.to_thread(get_puente_opencode)) is None:
            # El cambio de cerebro es explicito: si el servicio no esta, se avisa
            # y no se cambia solo
            return web.json_response({
                "success": False,
                "error": "El servicio de OpenCode no esta corriendo en esta PC. Arrancalo y proba de nuevo.",
                "cerebro": get_cerebro()
            }, status=503)
        anterior = get_cerebro()
        if destino == anterior:
            return web.json_response({"success": True, "cerebro": destino, "cambio": False})
        set_cerebro(destino)
        if destino == "antigravity":
            LAST_KNOWN_IDE_CHAT = ""
        print(f"[TARS Web] Cerebro cambiado explicitamente: {anterior} -> {destino}")
        return web.json_response({"success": True, "cerebro": destino, "cambio": True})
    except Exception as e:
        return web.json_response({"success": False, "error": str(e)}, status=500)


# ---------------------------------------------------------------------------
# M5: permisos de OpenCode desde el celular
# ---------------------------------------------------------------------------

PUSH_PERMISOS_ENVIADOS = {}  # chat_id -> request_id ya avisado por push

def _permiso_a_card(chat_id, entradas, estado=None):
    """Normaliza entradas de permisos a la forma de la card de la app."""
    fichas = []
    for per in entradas:
        if not isinstance(per, dict):
            continue
        rid = str(per.get("id") or per.get("requestID") or per.get("request_id") or "")
        if not rid:
            continue
        accion = str(per.get("action") or per.get("type") or "")
        recursos = per.get("resources") or per.get("patterns") or []
        fichas.append({
            "chat_id": chat_id,
            "request_id": rid,
            "action": accion,
            "resources": list(recursos) if isinstance(recursos, list) else [str(recursos)],
            "metadata": per.get("metadata") or {},
            "session_id": str((estado or {}).get("session_id") or "")
        })
    return fichas

def permisos_pendientes_puente():
    """
    Permisos pendientes de los chats mapeados con OpenCode.

    Primero el estado en memoria del puente (via SSE); si el chat esta
    procesando y no tiene pendiente marcado, reconcilia contra la API.
    """
    puente = get_puente_opencode()
    if puente is None:
        return []
    salida = []
    for chat_id in chats_opencode_mapeados().keys():
        try:
            estado = puente.estado_chat(chat_id)
        except Exception:
            estado = None
        estado = estado or {}
        pendiente = estado.get("permission_pending")
        if isinstance(pendiente, dict) and pendiente:
            fichas = _permiso_a_card(chat_id, [{
                "id": pendiente.get("id"),
                "action": pendiente.get("action"),
                "resources": pendiente.get("resources") or [],
                "metadata": pendiente.get("metadata") or {}
            }], estado)
            salida.extend(fichas)
            continue
        if not estado.get("is_processing"):
            continue
        session_id = str(estado.get("session_id") or "")
        if not session_id:
            continue
        try:
            crudos = puente.permisos_pendientes(session_id)
        except Exception as e:
            print(f"[TARS Web] Error leyendo permisos pendientes ({chat_id}): {e}")
            continue
        salida.extend(_permiso_a_card(chat_id, crudos, estado))
    return salida

def permisos_para_push():
    """Permisos nuevos para empujar al celular una sola vez por request."""
    outs = []
    for ficha in permisos_pendientes_puente():
        rid = ficha.get("request_id") or ""
        if rid and PUSH_PERMISOS_ENVIADOS.get(ficha["chat_id"]) == rid:
            continue
        outs.append(ficha)
    return outs

async def handle_opencode_permissions(request):
    fichas = await asyncio.to_thread(permisos_pendientes_puente)
    return web.json_response({"success": True, "pendientes": fichas, "cerebro": get_cerebro()})

async def handle_opencode_permission_reply(request):
    try:
        body = await request.json()
        request_id = str(body.get("request_id") or "").strip()
        decision = str(body.get("decision") or "once").strip().lower()
        if decision == "rejected":
            decision = "reject"
        if decision not in ("once", "always", "reject"):
            return web.json_response({"success": False, "error": "Decision invalida: use once, always o reject."}, status=400)
        chat_id = str(body.get("chat_id") or "").strip() or elegir_chat_opencode(None)
        if not chat_id:
            return web.json_response({"success": False, "error": "No hay un chat de OpenCode activo para responder el permiso."}, status=404)
        puente = get_puente_opencode()
        if puente is None:
            return web.json_response({"success": False, "error": "El servicio de OpenCode no esta accesible."}, status=503)
        session_id = puente.sesion_de_chat(chat_id) or ""
        if not session_id:
            return web.json_response({"success": False, "error": "Ese chat no tiene sesion de OpenCode."}, status=404)
        ok = await asyncio.to_thread(puente.responder_permiso, session_id, request_id, decision)
        if ok:
            PUSH_PERMISOS_ENVIADOS[chat_id] = request_id
        return web.json_response({"success": bool(ok), "chat_id": chat_id, "request_id": request_id, "decision": decision})
    except Exception as e:
        return web.json_response({"success": False, "error": str(e)}, status=500)


def turnos_listos_para_push():
    """Chats mapeados que quedaron en idle con respuesta sin notificar por push."""
    puente = get_puente_opencode()
    if puente is None:
        return []
    listos = []
    for chat_id in chats_opencode_mapeados().keys():
        try:
            estado = puente.estado_chat(chat_id)
        except Exception:
            estado = None
        if not estado or estado.get("is_processing"):
            continue
        msg_id = str(estado.get("assistant_message_id") or "")
        contenido = str(estado.get("last_message") or "")
        if not msg_id or not contenido.strip():
            continue
        if PUSH_ENTREGADOS_PUENTE.get(chat_id) == msg_id:
            continue
        listos.append({"chat_id": chat_id, "msg_id": msg_id, "contenido": contenido})
    return listos

async def sincronizar_desde_puente(last_idx, client_chat_id):
    """Rama de /api/sync con cerebro OpenCode, espejo del camino de Antigravity."""
    turno = await asyncio.to_thread(leer_turno_puente, client_chat_id)
    proc_info = (turno or {}).get("processing_info") if turno else _proc_info_vacia()
    estado = (turno or {}).get("estado") or {}
    modelo = estado.get("model")
    model_str = str(modelo.get("id") or "") if isinstance(modelo, dict) else ""

    data = {
        "has_new": False,
        "step_index": OPENCODE_ULTIMO_IDX.get(client_chat_id, 0),
        "chat_id": client_chat_id or "",
        "current_model": model_str,
        "chat_changed": False,
        "processing_info": proc_info,
        "processing_status": proc_info.get("tool_action", "") if proc_info.get("is_processing") else "",
        "permission_pending": estado.get("permission_pending") or None,
        "pc_audio_muted": get_pc_sound_muted(),
        "mobile_voice_muted": get_mobile_voice_muted(),
        "tars_mode": get_tars_mode(),
        "local_mode": get_connection_mode(),
        "active_pc": get_active_pc_info(),
        "cerebro": "opencode"
    }

    msg_id = str(estado.get("assistant_message_id") or "")
    entregado = OPENCODE_ENTREGADOS.get(client_chat_id or "", "")
    if turno and not proc_info.get("is_processing") and msg_id and msg_id != entregado:
        contenido = str(estado.get("last_message") or "")
        texto_original_tenia_respuesta = bool(contenido.strip())
        if not texto_original_tenia_respuesta:
            error_turno = str(estado.get("error") or "")
            if error_turno:
                contenido = f"OpenCode no pudo completar la respuesta: {error_turno[:180]}"
            else:
                # El turno termino bien pero el estado en memoria llego sin el
                # texto (stream corto a mitad). Reconcila con el historial por
                # API: el ultimo mensaje del rol tars es la respuesta real.
                chat_real = str(turno.get("chat_resuelto") or "")
                if chat_real:
                    puente_reconcila = await asyncio.to_thread(get_puente_opencode)
                    if puente_reconcila is not None:
                        try:
                            entradas = await asyncio.to_thread(puente_reconcila.historial_chat, chat_real, 3)
                            for entrada in reversed(entradas):
                                if str(entrada.get("rol") or "") == "tars":
                                    texto_hist = str(entrada.get("texto") or "").strip()
                                    if texto_hist:
                                        contenido = texto_hist
                                        break
                        except Exception as e:
                            print(f"[TARS Web] Reconciliacion de texto del turno no disponible ({chat_real}): {e}")
            if not contenido:
                contenido = "OpenCode no devolvio texto esta vez."
        if contenido.strip():
            idx = int(time.time())
            anterior = OPENCODE_ULTIMO_IDX.get(client_chat_id or "", 0)
            if idx <= anterior:
                idx = anterior + 1
            if client_chat_id:
                OPENCODE_ENTREGADOS[client_chat_id] = msg_id
                OPENCODE_ULTIMO_IDX[client_chat_id] = idx
                registros = TTS_TEXTOS_PUENTE.setdefault(client_chat_id, {})
                registros[idx] = contenido
                if len(registros) > 10:
                    TTS_TEXTOS_PUENTE[client_chat_id] = {k: v for k, v in list(registros.items())[-10:] if k != idx}
                    registros = TTS_TEXTOS_PUENTE[client_chat_id]
                    registros.setdefault(idx, contenido)
            media = await asyncio.to_thread(collect_turn_media_and_files, contenido, proc_info)
            audio_url = None
            clean_text = extract_conversational_speech(contenido)
            if clean_text in TTS_CACHE:
                cached = TTS_CACHE[clean_text]
                if cached and os.path.exists(os.path.join(MEDIA_DIR, os.path.basename(cached))):
                    audio_url = cached
            if not audio_url and texto_original_tenia_respuesta and not get_mobile_voice_muted():
                asyncio.create_task(generate_tts_file(contenido))
            audio_url = audio_url or f"/api/tts?step={idx}&chat_id={client_chat_id}"
            data.update({
                "has_new": True,
                "step_index": idx,
                "content": contenido,
                "media": media,
                "audio_url": audio_url
            })
    return web.json_response(data)

def format_friendly_pc_name(hostname, ip=""):
    h = (hostname or "").strip()
    hl = h.lower()
    if "lenovo" in hl or "yoga" in hl:
        return "Lenovo Yoga"
    if "pop-os" in hl or "pop_os" in hl:
        return "Pop!_OS"
    if h:
        return h[:18]
    return ip or "PC Local"

def get_active_pc_ip():
    st = _read_tars_state()
    val = str(st.get("active_pc_ip") or "local").strip()
    return val if val else "local"

def get_active_pc_info():
    st = _read_tars_state()
    ip = str(st.get("active_pc_ip") or "local").strip()
    local_hostname = socket.gethostname()
    local_friendly = format_friendly_pc_name(local_hostname)
    if ip == "local" or ip in ("127.0.0.1", "localhost"):
        return {
            "id": "local",
            "ip": get_tailscale_ip() or get_local_ip(),
            "name": local_friendly,
            "hostname": local_hostname,
            "is_local": True
        }
    return {
        "id": ip,
        "ip": ip,
        "name": st.get("active_pc_name") or format_friendly_pc_name("", ip),
        "hostname": st.get("active_pc_hostname") or ip,
        "is_local": False
    }

def is_remote_pc_active():
    ip = get_active_pc_ip()
    if ip in ("local", "127.0.0.1", "localhost", ""):
        return False
    my_ts = get_tailscale_ip()
    my_loc = get_local_ip()
    if ip in (my_ts, my_loc):
        return False
    return True

def check_tcp_port(ip, port=8443, timeout=0.45):
    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    s.settimeout(timeout)
    try:
        return s.connect_ex((ip, port)) == 0
    except Exception:
        return False
    finally:
        s.close()

def mark_remote_pc_unreachable(remote_ip):
    curr_ip = get_active_pc_ip()
    if curr_ip == remote_ip and curr_ip not in ("local", "127.0.0.1", ""):
        print(f"[TARS Web] PC remota {remote_ip} no responde. Auto-failover a modo local.")
        _write_tars_state({
            "active_pc_ip": "local",
            "active_pc_name": format_friendly_pc_name(socket.gethostname()),
            "active_pc_hostname": socket.gethostname()
        })

def remote_api_request(remote_ip, path, method="GET", json_body=None, timeout=4.0):
    if not _is_allowed_remote_host(remote_ip):
        return {"_proxy_error": "Host remoto no autorizado por politica de seguridad"}
    ctx = _create_verified_ssl_context()
    url = f"https://{remote_ip}:8443{path}"
    data_bytes = None
    headers = {"Authorization": f"Bearer {get_auth_token()}"}
    if json_body is not None:
        data_bytes = json.dumps(json_body).encode("utf-8")
        headers["Content-Type"] = "application/json"
    req = urllib.request.Request(url, data=data_bytes, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, context=ctx, timeout=timeout) as resp:
            raw = resp.read().decode("utf-8", errors="ignore")
            return json.loads(raw)
    except Exception as e:
        print(f"[TARS Web] Error proxy a PC remota ({remote_ip}{path}): {e}")
        mark_remote_pc_unreachable(remote_ip)
        return {"_proxy_error": str(e)}

def ensure_remote_media_cached(remote_ip, media_url):
    if not media_url or not str(media_url).startswith("/media/"):
        return
    if not _is_allowed_remote_host(remote_ip):
        return
    fname = _sanitize_download_filename(os.path.basename(media_url))
    local_dest = os.path.join(MEDIA_DIR, fname)
    if os.path.exists(local_dest) and os.path.getsize(local_dest) > 0:
        return
    ctx = _create_verified_ssl_context()
    url = f"https://{remote_ip}:8443/media/{_url_quote(fname)}"
    try:
        req = urllib.request.Request(url, headers={"Authorization": f"Bearer {get_auth_token()}"})
        with urllib.request.urlopen(req, context=ctx, timeout=15.0) as resp:
            content = resp.read()
            if content:
                with open(local_dest, "wb") as f:
                    f.write(content)
    except Exception as e:
        print(f"[TARS Web] Error descargando media remota {url}: {e}")

def discover_pcs():
    active_ip = get_active_pc_ip()
    local_hostname = socket.gethostname()
    local_ts_ip = get_tailscale_ip() or get_local_ip()
    local_friendly = format_friendly_pc_name(local_hostname, local_ts_ip)

    pcs = [{
        "id": "local",
        "ip": local_ts_ip,
        "name": local_friendly,
        "hostname": local_hostname,
        "os": "linux",
        "is_local": True,
        "online": True,
        "tars_online": True,
        "active": (not is_remote_pc_active()),
        "direct_url": f"https://{local_ts_ip}:8443"
    }]

    seen_ips = {local_ts_ip, get_local_ip(), "127.0.0.1"}

    # Auto-descubrir otras PCs de la red Tailscale
    try:
        out = subprocess.check_output(["tailscale", "status", "--json"], text=True, timeout=2.5)
        ts_data = json.loads(out)
        peers = ts_data.get("Peer") or {}
        for _, peer in peers.items():
            os_name = str(peer.get("OS") or "").lower()
            if os_name in ("android", "ios"):
                continue
            ips = peer.get("TailscaleIPs") or []
            ipv4 = next((x for x in ips if "." in x), "")
            if not ipv4 or ipv4 in seen_ips:
                continue
            seen_ips.add(ipv4)
            h_name = peer.get("HostName") or ipv4
            friendly = format_friendly_pc_name(h_name, ipv4)
            is_online = bool(peer.get("Online", False))
            tars_ok = check_tcp_port(ipv4, 8443, timeout=0.45) if is_online else False
            pcs.append({
                "id": ipv4,
                "ip": ipv4,
                "name": friendly,
                "hostname": h_name,
                "os": os_name or "pc",
                "is_local": False,
                "online": is_online,
                "tars_online": tars_ok,
                "active": (active_ip == ipv4),
                "direct_url": f"https://{ipv4}:8443"
            })
    except Exception as e:
        print(f"[TARS Web] Error consultando tailscale status: {e}")

    # Agregar PCs personalizadas guardadas manualmente
    st = _read_tars_state()
    for custom in (st.get("custom_pcs") or []):
        c_ip = str(custom.get("ip") or "").strip()
        if not c_ip or c_ip in seen_ips:
            continue
        seen_ips.add(c_ip)
        c_name = custom.get("name") or format_friendly_pc_name("", c_ip)
        tars_ok = check_tcp_port(c_ip, 8443, timeout=0.45)
        pcs.append({
            "id": c_ip,
            "ip": c_ip,
            "name": c_name,
            "hostname": c_ip,
            "os": "pc",
            "is_local": False,
            "online": tars_ok,
            "tars_online": tars_ok,
            "active": (active_ip == c_ip),
            "direct_url": f"https://{c_ip}:8443"
        })

    return {
        "active_pc": get_active_pc_info(),
        "pcs": pcs
    }

async def handle_get_pcs(request):
    data = await asyncio.to_thread(discover_pcs)
    return web.json_response(data)

async def handle_select_pc(request):
    try:
        body = await request.json()
        target_id = str(body.get("id") or body.get("ip") or "local").strip()
        target_name = str(body.get("name") or "").strip()
        target_hostname = str(body.get("hostname") or "").strip()

        my_ts = get_tailscale_ip()
        my_loc = get_local_ip()
        if target_id in ("local", "127.0.0.1", "localhost", my_ts, my_loc):
            _write_tars_state({
                "active_pc_ip": "local",
                "active_pc_name": format_friendly_pc_name(socket.gethostname()),
                "active_pc_hostname": socket.gethostname()
            })
            # Actualizar indice de notificacion local para no re-disparar mensajes viejos
            try:
                idx, _, _ = await asyncio.to_thread(get_latest_transcript_message)
                LAST_NOTIFIED_STEP["idx"] = idx
            except Exception:
                pass
        else:
            if not _is_allowed_remote_host(target_id):
                return web.json_response({"success": False, "error": "Host remoto no permitido: solo nodos Tailscale (.ts.net o 100.64.0.0/10)"}, status=403)
            if not target_name:
                target_name = format_friendly_pc_name(target_hostname, target_id)
            _write_tars_state({
                "active_pc_ip": target_id,
                "active_pc_name": target_name,
                "active_pc_hostname": target_hostname or target_id
            })
            # Sincronizar ultimo step_index de la PC remota para no notificar mensajes viejos
            try:
                rem_sync = await asyncio.to_thread(remote_api_request, target_id, "/api/sync?last_index=999999", "GET", None, 2.5)
                if isinstance(rem_sync, dict) and "step_index" in rem_sync:
                    LAST_NOTIFIED_STEP["idx"] = int(rem_sync.get("step_index") or 0)
            except Exception:
                pass

        return web.json_response({
            "success": True,
            "active_pc": get_active_pc_info()
        })
    except Exception as e:
        return web.json_response({"success": False, "error": str(e)}, status=500)

async def handle_add_pc(request):
    try:
        body = await request.json()
        raw_ip = str(body.get("ip") or "").strip()
        raw_ip = re.sub(r"^https?://", "", raw_ip).split(":")[0].split("/")[0].strip()
        name = str(body.get("name") or "").strip() or format_friendly_pc_name("", raw_ip)
        if not raw_ip or not _is_allowed_remote_host(raw_ip):
            return web.json_response({"success": False, "error": "IP o host remoto no permitido: use una IP Tailscale (100.64.0.0/10) o dominio .ts.net"}, status=403)
        st = _read_tars_state()
        custom_pcs = [c for c in (st.get("custom_pcs") or []) if c.get("ip") != raw_ip]
        custom_pcs.append({"ip": raw_ip, "name": name})
        _write_tars_state({
            "custom_pcs": custom_pcs,
            "active_pc_ip": raw_ip,
            "active_pc_name": name,
            "active_pc_hostname": raw_ip
        })
        data = await asyncio.to_thread(discover_pcs)
        return web.json_response({"success": True, **data})
    except Exception as e:
        return web.json_response({"success": False, "error": str(e)}, status=500)

def get_pc_sound_muted():
    return bool(_read_tars_state().get("pc_audio_muted", False))

def set_pc_sound_muted(muted):
    try:
        ok = _write_tars_state({"pc_audio_muted": bool(muted)})
        if muted:
            for pat in ("ffplay.*antigravity_response", "tars_player.py", "paplay.*antigravity_response"):
                try:
                    subprocess.run(["pkill", "-9", "-f", pat], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=2)
                except Exception:
                    pass
        return ok
    except Exception as e:
        print(f"[TARS Web] Error guardando estado sonido PC: {e}")
        return False

def get_mobile_voice_muted():
    return bool(_read_tars_state().get("mobile_voice_muted", False))

def set_mobile_voice_muted(muted):
    return _write_tars_state({"mobile_voice_muted": bool(muted)})

async def handle_toggle_mobile_voice(request):
    try:
        target_state = None
        try:
            body = await request.json()
            if isinstance(body, dict) and "muted" in body:
                target_state = bool(body["muted"])
        except Exception:
            pass
        if target_state is None:
            curr = get_mobile_voice_muted()
            target_state = not curr
        await asyncio.to_thread(set_mobile_voice_muted, target_state)
        return web.json_response({"success": True, "mobile_voice_muted": target_state})
    except Exception as e:
        return web.json_response({"success": False, "error": str(e)}, status=500)

def get_tars_mode():
    try:
        st = _read_tars_state()
        return st.get("mode", "auto")
    except Exception:
        return "auto"

def set_tars_mode(mode):
    try:
        if mode not in ("auto", "button", "off"):
            mode = "auto"
        _write_tars_state({"mode": mode})
        mode_label = "Modo: Verde - Escucha Automatica" if mode == "auto" else ("Modo: Amarillo - Solo Boton F12" if mode == "button" else "Modo: Rojo - Silencio Total")
        try:
            subprocess.run(["notify-send", "TARS", mode_label, "-t", "2000"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        except Exception:
            pass
        return True
    except Exception as e:
        print(f"[TARS Web] Error actualizando modo: {e}")
        return False

async def handle_get_mode(request):
    try:
        if is_remote_pc_active():
            rem_ip = get_active_pc_ip()
            rem_res = await asyncio.to_thread(remote_api_request, rem_ip, "/api/mode", "GET")
            if isinstance(rem_res, dict) and "mode" in rem_res:
                return web.json_response(rem_res)
        return web.json_response({"success": True, "mode": get_tars_mode()})
    except Exception as e:
        return web.json_response({"success": False, "error": str(e)}, status=500)

async def handle_set_mode(request):
    try:
        body = await request.json()
        target_mode = str(body.get("mode") or "auto").strip().lower()
        if is_remote_pc_active():
            rem_ip = get_active_pc_ip()
            rem_res = await asyncio.to_thread(remote_api_request, rem_ip, "/api/mode", "POST", {"mode": target_mode})
            if isinstance(rem_res, dict) and "mode" in rem_res:
                return web.json_response(rem_res)
        await asyncio.to_thread(set_tars_mode, target_mode)
        return web.json_response({"success": True, "mode": target_mode})
    except Exception as e:
        return web.json_response({"success": False, "error": str(e)}, status=500)

async def handle_get_pc_sound(request):
    try:
        if is_remote_pc_active():
            rem_ip = get_active_pc_ip()
            rem_res = await asyncio.to_thread(remote_api_request, rem_ip, "/api/pc_sound", "GET")
            if isinstance(rem_res, dict) and "pc_audio_muted" in rem_res:
                return web.json_response(rem_res)
        return web.json_response({"success": True, "pc_audio_muted": get_pc_sound_muted()})
    except Exception as e:
        return web.json_response({"success": False, "error": str(e)}, status=500)

async def handle_toggle_pc_sound(request):
    try:
        if is_remote_pc_active():
            rem_ip = get_active_pc_ip()
            rem_res = await asyncio.to_thread(remote_api_request, rem_ip, "/api/toggle_pc_sound", "POST", {})
            if isinstance(rem_res, dict) and "pc_audio_muted" in rem_res:
                return web.json_response(rem_res)
        curr = get_pc_sound_muted()
        new_state = not curr
        await asyncio.to_thread(set_pc_sound_muted, new_state)
        return web.json_response({"success": True, "pc_audio_muted": new_state})
    except Exception as e:
        return web.json_response({"success": False, "error": str(e)}, status=500)

def get_connection_mode():
    try:
        st = _read_tars_state()
        return bool(st.get("local_mode", True))
    except Exception:
        return True

def set_connection_mode(local_mode):
    return _write_tars_state({"local_mode": bool(local_mode)})

async def handle_get_connection_mode(request):
    try:
        local_mode = get_connection_mode()
        loc_ip, ts_ip, magic_dns = await asyncio.to_thread(
            lambda: (get_local_ip(), get_tailscale_ip(), get_tailscale_magicdns())
        )
        port = 8443
        local_url = f"https://{loc_ip}:{port}" if loc_ip else ""
        tailscale_url = f"https://{magic_dns}:{port}" if magic_dns else (f"https://{ts_ip}:{port}" if ts_ip else "")
        tok = get_auth_token()
        cert_fp = get_cert_sha256_fingerprint()
        q = _build_qr_query(tok, cert_fp)
        qr_local = await asyncio.to_thread(generate_qr_data_url, f"{local_url}{q}" if local_url else "")
        qr_tailscale = await asyncio.to_thread(generate_qr_data_url, f"{tailscale_url}{q}" if tailscale_url else "")
        return web.json_response({
            "success": True,
            "local_mode": local_mode,
            "local_ip": loc_ip,
            "tailscale_ip": ts_ip,
            "tailscale_magicdns": magic_dns,
            "local_url": local_url,
            "tailscale_url": tailscale_url,
            "cert_fingerprint": cert_fp,
            "qr_local": qr_local,
            "qr_tailscale": qr_tailscale
        })
    except Exception as e:
        return web.json_response({"success": False, "error": str(e)}, status=500)

async def handle_set_connection_mode(request):
    try:
        body = await request.json()
        local_mode = bool(body.get("local_mode", True))
        ok = await asyncio.to_thread(set_connection_mode, local_mode)
        loc_ip, ts_ip, magic_dns = await asyncio.to_thread(
            lambda: (get_local_ip(), get_tailscale_ip(), get_tailscale_magicdns())
        )
        port = 8443
        local_url = f"https://{loc_ip}:{port}" if loc_ip else ""
        tailscale_url = f"https://{magic_dns}:{port}" if magic_dns else (f"https://{ts_ip}:{port}" if ts_ip else "")
        return web.json_response({
            "success": ok,
            "local_mode": local_mode,
            "local_ip": loc_ip,
            "tailscale_ip": ts_ip,
            "tailscale_magicdns": magic_dns,
            "local_url": local_url,
            "tailscale_url": tailscale_url
        })
    except Exception as e:
        return web.json_response({"success": False, "error": str(e)}, status=500)

REMOTE_CHATS_CACHE_FILE = os.path.join(DEFAULT_CONFIG_DIR, "tars_remote_chats_cache.json")

def _read_remote_chats_cache():
    try:
        if os.path.exists(REMOTE_CHATS_CACHE_FILE):
            with open(REMOTE_CHATS_CACHE_FILE, "r", encoding="utf-8") as f:
                data = json.load(f)
                return data if isinstance(data, dict) else {}
    except Exception:
        pass
    return {}

def _write_remote_chats_cache(cache_data):
    try:
        _write_json_atomic(REMOTE_CHATS_CACHE_FILE, cache_data, mode=0o600)
    except Exception:
        pass

async def handle_get_chats(request):
    mode = request.query.get("mode", "").strip().lower()
    local_data = await asyncio.to_thread(get_antigravity_chats)
    local_chats = local_data.get("chats", [])
    current_id = local_data.get("current_id", "")

    # Si se solicita solo local (usado entre nodos para evitar bucle infinito)
    if mode == "local_only":
        return web.json_response(local_data)

    pcs_data = await asyncio.to_thread(discover_pcs)
    peers = pcs_data.get("pcs", [])
    active_ip = get_active_pc_ip()

    cache = _read_remote_chats_cache()
    remote_chats_all = []

    # Consultar cada PC peer conocida (Tailscale)
    for p in peers:
        p_ip = p.get("ip")
        if not p_ip or p.get("is_local"):
            continue
        p_name = p.get("name") or format_friendly_pc_name(p.get("hostname", ""), p_ip)
        tars_ok = bool(p.get("tars_online"))
        fetched_chats = None

        if tars_ok:
            try:
                rem_res = await asyncio.to_thread(remote_api_request, p_ip, "/api/chats?mode=local_only", "GET", None, 2.0)
                if isinstance(rem_res, dict) and "chats" in rem_res:
                    fetched_chats = rem_res.get("chats", [])
                    cache[p_ip] = {
                        "name": p_name,
                        "updated_at": time.time(),
                        "current_id": rem_res.get("current_id", ""),
                        "chats": fetched_chats
                    }
                    _write_remote_chats_cache(cache)
            except Exception:
                pass

        if fetched_chats is not None:
            for c in fetched_chats:
                c_copy = dict(c)
                c_copy["pc_id"] = p_ip
                c_copy["pc_name"] = p_name
                c_copy["is_local"] = False
                c_copy["pc_online"] = True
                remote_chats_all.append(c_copy)
        else:
            cached_entry = cache.get(p_ip, {})
            cached_chats = cached_entry.get("chats", [])
            for c in cached_chats:
                c_copy = dict(c)
                c_copy["pc_id"] = p_ip
                c_copy["pc_name"] = p_name
                c_copy["is_local"] = False
                c_copy["pc_online"] = False
                c_copy["active"] = False
                remote_chats_all.append(c_copy)

    # Fusionar ordenando segun la PC activa
    if is_remote_pc_active():
        primary = [c for c in remote_chats_all if c.get("pc_id") == active_ip]
        primary.extend(local_chats)
        primary.extend([c for c in remote_chats_all if c.get("pc_id") != active_ip])
        combined = primary
        rem_active = cache.get(active_ip, {})
        rem_cur = rem_active.get("current_id") or (combined[0]["id"] if combined else "")
        if rem_cur:
            current_id = rem_cur
    else:
        combined = list(local_chats)
        combined.extend(remote_chats_all)

    # Chats con sesion de OpenCode: solo se incluyen si el extra OpenCode esta activo o se solicita explicitamente.
    include_opencode = request.query.get("include_opencode", "").strip() == "1"
    if mode != "local_only" and (include_opencode or get_cerebro() == "opencode"):
        mapa_open = chats_opencode_mapeados()
        ultimo_chat_open = ""
        ultima_actualizacion = 0
        for cid, entrada in mapa_open.items():
            actualizado = int(entrada.get("actualizado") or 0)
            if actualizado >= ultima_actualizacion:
                ultima_actualizacion, ultimo_chat_open = actualizado, cid
        cerebro_local = get_cerebro()
        sids_mapeados = {str(e.get("session_id") or "") for e in mapa_open.values()}
        for cid, entrada in mapa_open.items():
            act_ts = float(entrada.get("actualizado") or 0)
            combined.append({
                "id": cid,
                "title": entrada.get("titulo") or "Chat OpenCode",
                "is_local": True,
                "active": (cerebro_local == "opencode" and cid == ultimo_chat_open),
                "pinned": False,
                "mtime": act_ts,
                "last_used": act_ts,
                "cerebro": "opencode",
                "pc_id": ""
            })
        # Sesiones de OpenCode vivas sin chat de TARS: aparecen por su
        # sessionID con su titulo real y no necesitan haber tenido un turno
        # desde la app. Al elegirlas, switch_chat escribe el vinculo.
        sids_listados = await asyncio.to_thread(sesiones_opencode_listadas)
        titulos_vivos = {s["session_id"]: s["titulo"] for s in sids_listados}
        for sesion in sids_listados:
            sid = sesion["session_id"]
            if sid in sids_mapeados:
                continue
            ses_ts = float(sesion.get("actualizada") or sesion.get("actualizado") or 0)
            combined.append({
                "id": sid,
                "title": sesion["titulo"] or "Chat OpenCode",
                "is_local": True,
                "active": False,
                "pinned": False,
                "mtime": ses_ts,
                "last_used": ses_ts,
                "cerebro": "opencode",
                "pc_id": ""
            })
        # Titulos siempre frescos: si OpenCode retitulo la sesion, uso el vivo
        # solo en la respuesta, sin reescribir el mapa desde una lectura.
        for chat in combined:
            if chat.get("cerebro") != "opencode":
                continue
            entrada_mapa = mapa_open.get(chat["id"]) or {}
            vivo = titulos_vivos.get(str(entrada_mapa.get("session_id") or ""))
            if vivo:
                chat["title"] = vivo
        if cerebro_local == "opencode" and ultimo_chat_open:
            current_id = ultimo_chat_open
            if combined:
                for c in combined:
                    c["active"] = (c.get("id") == ultimo_chat_open)

    # Ordenar resultado final: pineados primero y luego por ultima modificacion / ultimo uso
    combined.sort(
        key=lambda c: (1 if c.get("pinned") else 0, float(c.get("last_used") or c.get("mtime") or 0.0)),
        reverse=True,
    )

    return web.json_response({
        "current_id": current_id,
        "active_pc": get_active_pc_info(),
        "chats": combined
    })

async def handle_switch_chat(request):
    global LAST_KNOWN_IDE_CHAT
    try:
        data = await request.json()
        target = data.get("target") or data.get("id") or data.get("direction") or ""
        target_pc_id = str(data.get("pc_id") or "").strip()
        if not target:
            return web.json_response({"success": False, "error": "Debe indicar objetivo o direccion"}, status=400)
        if target not in ("siguiente", "anterior"):
            _touch_chat_last_used(target)

        # Si no se pasó pc_id explícito, buscar a qué PC pertenece en el cache o chats locales
        cache = _read_remote_chats_cache()
        if not target_pc_id:
            for ip, cdata in cache.items():
                for c in cdata.get("chats", []):
                    if c.get("id") == target:
                        target_pc_id = ip
                        break
                if target_pc_id:
                    break

        my_ts = get_tailscale_ip()
        my_loc = get_local_ip()

        # Chat con sesion de OpenCode: resolvemos historial por el puente sin
        # tocar Antigravity (M3). Lectura pura.
        mapa_open = chats_opencode_mapeados()

        # Sesion de OpenCode elegida directo del selector por su sessionID y
        # sin vinculo en el mapa: el switch escribe el vinculo (unico dato que
        # persiste; no crea sesion ni toca Antigravity) y sigue por el camino
        # del mapa, igual que un chat viejo.
        if target not in mapa_open and str(target).startswith("ses_"):
            puente_vincula = get_puente_opencode()
            if puente_vincula is not None:
                try:
                    candidatos = await asyncio.to_thread(puente_vincula.listar_sesiones, 60)
                    elegida = next((s for s in candidatos if s.get("session_id") == target), None)
                    if elegida is not None:
                        await asyncio.to_thread(
                            puente_vincula.vincular_chat,
                            target,
                            target,
                            str(elegida.get("titulo") or "Chat OpenCode")
                        )
                        mapa_open = chats_opencode_mapeados()
                        print(f"[TARS Web] Chat OpenCode vinculado desde el selector: {target[:16]}")
                except Exception as e:
                    print(f"[TARS Web] Error vinculando sesion de OpenCode ({str(target)[:16]}): {e}")

        if target in mapa_open:
            # Historial completo de la sesion: "todo lo que se ve en OpenCode",
            # no solo los ultimos 10 turnos del camino de Antigravity.
            hist = await asyncio.to_thread(historial_desde_puente, target, 100)
            return web.json_response({
                "success": True,
                "id": target,
                "title": mapa_open[target].get("titulo") or "Chat OpenCode",
                "messages": hist.get("messages", []),
                "last_step_index": hist.get("last_step_index", 0),
                "cerebro": "opencode",
                "active_pc": get_active_pc_info()
            })

        # Si el chat pertenece a una PC remota
        if target_pc_id and target_pc_id not in ("local", "127.0.0.1", "localhost", my_ts, my_loc):
            p_name = format_friendly_pc_name("", target_pc_id)
            if target_pc_id in cache:
                p_name = cache[target_pc_id].get("name") or p_name

            _write_tars_state({
                "active_pc_ip": target_pc_id,
                "active_pc_name": p_name,
                "active_pc_hostname": target_pc_id
            })
            LAST_KNOWN_IDE_CHAT = ""

            rem_res = await asyncio.to_thread(remote_api_request, target_pc_id, "/api/switch_chat", "POST", {"target": target})
            if isinstance(rem_res, dict) and not rem_res.get("_proxy_error"):
                rem_res["active_pc"] = get_active_pc_info()
                return web.json_response(rem_res)

            return web.json_response({
                "success": False,
                "offline": True,
                "error": f"{p_name} está apagada o fuera de línea. Puedes ver el historial en caché.",
                "active_pc": get_active_pc_info()
            })

        # Si el chat es local
        _write_tars_state({
            "active_pc_ip": "local",
            "active_pc_name": format_friendly_pc_name(socket.gethostname()),
            "active_pc_hostname": socket.gethostname()
        })
        LAST_KNOWN_IDE_CHAT = ""

        result = await asyncio.to_thread(switch_antigravity_chat, target)
        if isinstance(result, dict) and result.get("success") and result.get("id"):
            hist = await asyncio.to_thread(get_chat_history, result["id"], 10)
            result["messages"] = hist.get("messages", [])
            result["last_step_index"] = hist.get("last_step_index", 0)
        result["active_pc"] = get_active_pc_info()
        return web.json_response(result)
    except Exception as e:
        return web.json_response({"success": False, "error": str(e)}, status=500)

def get_current_antigravity_model():
    js = r"""(() => {
        const btn = document.querySelector('[data-testid="model-selector-trigger"], button[aria-label^="Select model"]');
        return btn ? btn.innerText.trim().replace(/\s+/g, ' ') : '';
    })()"""
    val = eval_in_antigravity(js)
    return val if isinstance(val, str) else ""

def get_antigravity_models():
    current_model = get_current_antigravity_model()
    eval_in_antigravity(r"""(() => {
        const items = document.querySelectorAll('[role="menuitem"]');
        if (!items.length) {
            const btn = document.querySelector('[data-testid="model-selector-trigger"], button[aria-label^="Select model"]');
            if (btn) btn.click();
        }
    })()""")
    time.sleep(0.3)

    # Abrir brevemente el submenu de Orchestrator para leer sus submodelos
    eval_in_antigravity(r"""(() => {
        const orch = document.querySelector('[data-testid="model-selector-orchestrator"]');
        if (orch) {
            orch.focus();
            orch.dispatchEvent(new KeyboardEvent('keydown', {key: 'ArrowRight', code: 'ArrowRight', bubbles: true}));
        }
    })()""")
    time.sleep(0.28)

    js_read = r"""(() => {
        const btn = document.querySelector('[data-testid="model-selector-trigger"], button[aria-label^="Select model"]');
        const curr = btn ? btn.innerText.trim().replace(/\s+/g, ' ') : '';
        const models = [];
        const seenNames = new Set();

        const effortRows = Array.from(document.querySelectorAll('[data-testid="model-selector-effort-group-row"], [role="menuitem"]'));
        for (const el of effortRows) {
            const tid = el.getAttribute('data-testid') || '';
            if (tid === 'model-selector-view-usage' || tid === 'model-selector-plan-footer' || tid === 'orchestrator-picker-row' || tid === 'model-selector-orchestrator') {
                continue;
            }
            const rawLines = (el.innerText || '').split('\n').map(s => s.trim()).filter(Boolean);
            if (!rawLines.length || rawLines[0] === 'View Usage' || rawLines[0].startsWith('Google AI')) continue;
            const baseEl = el.querySelector('[data-model-base]');
            const name = baseEl ? baseEl.getAttribute('data-model-base') : rawLines[0];
            if (!name || seenNames.has(name)) continue;
            seenNames.add(name);
            const hasEffort = Boolean(baseEl) || el.getAttribute('aria-haspopup') === 'menu';
            const effort = (hasEffort && rawLines.length > 1 && ['Low', 'Medium', 'High'].includes(rawLines[1])) ? rawLines[1] : '';
            const badge = rawLines.find(x => x === 'New' || x === 'Leaving Soon' || x === 'Notice') || '';
            const active = !curr.toLowerCase().startsWith('orchestrator') && curr.toLowerCase().startsWith(name.toLowerCase());
            models.push({
                name: name,
                effort: effort,
                has_effort: hasEffort,
                badge: badge,
                active: active,
                is_orchestrator: false
            });
        }

        const orchRow = document.querySelector('[data-testid="model-selector-orchestrator"]');
        if (orchRow) {
            const orchLines = (orchRow.innerText || '').split('\n').map(s => s.trim()).filter(Boolean);
            const subRows = Array.from(document.querySelectorAll('[data-testid="orchestrator-picker-row"]'));
            const subModels = [];
            const subSeen = new Set();
            for (const sub of subRows) {
                const sl = (sub.innerText || '').split('\n').map(s => s.trim()).filter(Boolean);
                if (!sl.length) continue;
                const sLabel = sl.join(' ');
                if (subSeen.has(sLabel)) continue;
                subSeen.add(sLabel);
                subModels.push({
                    name: sl[0],
                    effort: sl[1] || '',
                    label: sLabel,
                    active: curr.toLowerCase().startsWith('orchestrator') && curr.toLowerCase().includes(sLabel.toLowerCase())
                });
            }
            const orchActive = curr.toLowerCase().startsWith('orchestrator');
            const orchBadge = orchLines.find(x => x === 'New' || x === 'Leaving Soon') || '';
            models.push({
                name: 'Orchestrator',
                effort: orchLines[1] || '',
                has_effort: false,
                badge: orchBadge,
                active: orchActive,
                is_orchestrator: true,
                sub_models: subModels
            });
        }

        document.dispatchEvent(new KeyboardEvent('keydown', {key: 'Escape', code: 'Escape', bubbles: true}));
        document.dispatchEvent(new KeyboardEvent('keydown', {key: 'Escape', code: 'Escape', bubbles: true}));
        if (btn && btn.getAttribute('aria-expanded') === 'true') btn.click();
        return { current_model: curr, models: models };
    })()"""
    res = eval_in_antigravity(js_read)
    if isinstance(res, dict) and res.get("models"):
        return res
    default_models = [
        {"name": "Gemini 4 Neon", "effort": "Medium", "has_effort": True, "badge": "New", "active": "Neon" in current_model and "Orchestrator" not in current_model, "is_orchestrator": False},
        {"name": "Gemini 4 Carbon", "effort": "Medium", "has_effort": True, "badge": "", "active": "Carbon" in current_model and "Orchestrator" not in current_model, "is_orchestrator": False},
        {"name": "Gemini 4 Hydrogen", "effort": "Medium", "has_effort": True, "badge": "", "active": "Hydrogen" in current_model and "Orchestrator" not in current_model, "is_orchestrator": False},
        {"name": "Orchestrator", "effort": "Gemini 4 Neon High", "has_effort": False, "badge": "New", "active": "Orchestrator" in current_model, "is_orchestrator": True, "sub_models": [
            {"name": "Gemini 4 Neon", "effort": "High", "label": "Gemini 4 Neon High", "active": "Orchestrator Gemini 4 Neon High" in current_model},
            {"name": "Gemini 4 Carbon", "effort": "Medium", "label": "Gemini 4 Carbon Medium", "active": "Orchestrator Gemini 4 Carbon Medium" in current_model},
            {"name": "Claude Opus 5.5", "effort": "Medium", "label": "Claude Opus 5.5 Medium", "active": "Orchestrator Claude Opus 5.5 Medium" in current_model},
        ]},
        {"name": "Claude Opus 5.5", "effort": "Medium", "has_effort": True, "badge": "", "active": "Opus" in current_model and "Orchestrator" not in current_model, "is_orchestrator": False},
        {"name": "Claude Sonnet 5.5", "effort": "Medium", "has_effort": True, "badge": "", "active": "Sonnet" in current_model and "Orchestrator" not in current_model, "is_orchestrator": False},
    ]
    return {"current_model": current_model, "models": default_models}

def switch_antigravity_model(model_name, effort=None, is_orchestrator=False):
    if not model_name:
        return {"success": False, "error": "Nombre de modelo vacio"}

    print(f"[TARS Web] Cambiando modelo -> '{model_name}' effort={effort} orch={is_orchestrator}")

    target_json = json.dumps(model_name.strip())
    effort_json = json.dumps((effort or "").strip())

    # Paso 1: Cerrar menu si estuviera abierto
    eval_in_antigravity(r"""(() => {
        document.dispatchEvent(new KeyboardEvent('keydown', {key: 'Escape', code: 'Escape', bubbles: true}));
        const btn = document.querySelector('[data-testid="model-selector-trigger"], button[aria-label^="Select model"]');
        if (btn && btn.getAttribute('aria-expanded') === 'true') btn.click();
    })()""")
    time.sleep(0.15)

    # Paso 2: Abrir el menu
    open_res = eval_in_antigravity(r"""(() => {
        const btn = document.querySelector('[data-testid="model-selector-trigger"], button[aria-label^="Select model"]');
        if (!btn) return 'NO_BTN';
        btn.click();
        return 'opened';
    })()""")
    time.sleep(0.35)
    if open_res != "opened":
        return {"success": False, "error": "No se encontro el selector de modelos en Antigravity"}

    if is_orchestrator or model_name.strip().lower().startswith("orchestrator"):
        eval_in_antigravity(r"""(() => {
            const orch = document.querySelector('[data-testid="model-selector-orchestrator"]');
            if (orch) {
                orch.focus();
                orch.dispatchEvent(new KeyboardEvent('keydown', {key: 'ArrowRight', code: 'ArrowRight', bubbles: true}));
            }
        })()""")
        time.sleep(0.32)
        sub_target = (effort or model_name.replace("Orchestrator", "")).strip()
        sub_json = json.dumps(sub_target.lower())
        click_res = eval_in_antigravity(f"""(() => {{
            const want = {sub_json};
            const rows = Array.from(document.querySelectorAll('[data-testid="orchestrator-picker-row"]'));
            let picked = null;
            if (want) {{
                picked = rows.find(r => (r.innerText || '').replace(/\\s+/g, ' ').toLowerCase().includes(want));
            }}
            if (!picked) picked = rows[0];
            if (picked) {{
                picked.click();
                return 'clicked_orch: ' + (picked.innerText || '').replace(/\\s+/g, ' ').trim();
            }}
            document.dispatchEvent(new KeyboardEvent('keydown', {{key: 'Escape', code: 'Escape', bubbles: true}}));
            return 'ORCH_ROW_NOT_FOUND';
        }})()""")
        print(f"[TARS Web] Click Orchestrator: {click_res}")
    elif effort:
        focus_res = eval_in_antigravity(f"""(() => {{
            const target = {target_json}.toLowerCase();
            const items = Array.from(document.querySelectorAll('[data-testid="model-selector-effort-group-row"], [role="menuitem"]'));
            const item = items.find(el => {{
                if (el.getAttribute('data-testid') === 'model-selector-orchestrator') return false;
                const base = (el.querySelector('[data-model-base]')?.getAttribute('data-model-base') || '').toLowerCase();
                return (base && base === target) || (el.innerText || '').toLowerCase().includes(target);
            }});
            if (!item) return 'ITEM_NOT_FOUND: ' + target;
            item.focus();
            item.dispatchEvent(new KeyboardEvent('keydown', {{key: 'ArrowRight', code: 'ArrowRight', bubbles: true}}));
            return 'arrow_sent: ' + (item.innerText || '').trim().slice(0, 30);
        }})()""")
        time.sleep(0.32)
        click_res = eval_in_antigravity(f"""(() => {{
            const eff = {effort_json}.toLowerCase();
            const items = Array.from(document.querySelectorAll('[role="menuitem"], [role="menuitemradio"]'));
            const sub = items.find(el => (el.innerText || '').trim().toLowerCase() === eff);
            if (sub) {{ sub.click(); return 'clicked_effort: ' + (sub.innerText || '').trim(); }}
            const target = {target_json}.toLowerCase();
            const mainItem = items.find(el => (el.innerText || '').toLowerCase().includes(target));
            if (mainItem) {{ mainItem.click(); return 'clicked_main_fallback'; }}
            document.dispatchEvent(new KeyboardEvent('keydown', {{key: 'Escape', code: 'Escape', bubbles: true}}));
            return 'NOTHING_FOUND';
        }})()""")
        print(f"[TARS Web] Click effort: {focus_res} -> {click_res}")
    else:
        click_res = eval_in_antigravity(f"""(() => {{
            const target = {target_json}.toLowerCase();
            const items = Array.from(document.querySelectorAll('[data-testid="model-selector-effort-group-row"], [role="menuitem"]'));
            const item = items.find(el => {{
                const base = (el.querySelector('[data-model-base]')?.getAttribute('data-model-base') || '').toLowerCase();
                return (base && base === target) || (el.innerText || '').toLowerCase().includes(target);
            }});
            if (!item) {{
                document.dispatchEvent(new KeyboardEvent('keydown', {{key: 'Escape', code: 'Escape', bubbles: true}}));
                return 'ITEM_NOT_FOUND';
            }}
            item.click();
            return 'clicked: ' + (item.innerText || '').trim().slice(0, 30);
        }})()""")
        print(f"[TARS Web] Click modelo: {click_res}")

    time.sleep(0.32)
    # Garantizar que ningun menu quede abierto
    eval_in_antigravity(r"""(() => {
        const btn = document.querySelector('[data-testid="model-selector-trigger"], button[aria-label^="Select model"]');
        if (btn && btn.getAttribute('aria-expanded') === 'true') {
            document.dispatchEvent(new KeyboardEvent('keydown', {key: 'Escape', code: 'Escape', bubbles: true}));
        }
    })()""")

    new_model = get_current_antigravity_model()
    print(f"[TARS Web] Modelo resultante: '{new_model}'")
    return {"success": True, "current_model": new_model or model_name}

async def handle_get_models(request):
    if is_remote_pc_active():
        rem_ip = get_active_pc_ip()
        rem_models = await asyncio.to_thread(remote_api_request, rem_ip, "/api/models", "GET")
        if isinstance(rem_models, dict) and "models" in rem_models:
            return web.json_response(rem_models)
    # Cerebro OpenCode: modelos desde el puente, misma forma del modal (M4)
    if get_cerebro() == "opencode":
        data = await asyncio.to_thread(modelos_desde_puente)
        return web.json_response(data)
    data = await asyncio.to_thread(get_antigravity_models)
    return web.json_response(data)

async def handle_switch_model(request):
    try:
        data = await request.json()
        if is_remote_pc_active():
            rem_ip = get_active_pc_ip()
            rem_res = await asyncio.to_thread(remote_api_request, rem_ip, "/api/switch_model", "POST", data)
            if isinstance(rem_res, dict) and not rem_res.get("_proxy_error"):
                return web.json_response(rem_res)
        # Cerebro OpenCode: aplicar el modelo al chat activo via puente (M4)
        if get_cerebro() == "opencode":
            body = data or {}
            modelo_id = str(body.get("model_id") or body.get("id") or "").strip()
            if not modelo_id:
                crudo = str(body.get("model") or body.get("name") or "").strip()
                if "/" in crudo:
                    pref, _separador, resto = crudo.partition("/")
                    if resto:
                        modelo_id = resto
                    else:
                        modelo_id = pref
                else:
                    modelo_id = crudo
            variante = str(body.get("variant") or body.get("effort") or "").strip() or None
            proveedor = str(body.get("provider") or "").strip() or None
            res = await asyncio.to_thread(
                aplicar_modelo_puente,
                modelo_id,
                variante,
                proveedor,
                str(body.get("chat_id") or "").strip() or None
            )
            return web.json_response(res)
        model_name = data.get("model") or data.get("name") or ""
        effort = data.get("effort") or None
        is_orchestrator = bool(data.get("is_orchestrator", False))
        res = await asyncio.to_thread(switch_antigravity_model, model_name, effort, is_orchestrator)
        return web.json_response(res)
    except Exception as e:
        return web.json_response({"success": False, "error": str(e)}, status=500)


# --- Antigravity 2.0: Permisos (Turbo), Tarjetas Interactivas (ask_question/aprobaciones) y Slash ---

_SYNC_SNAPSHOT_CACHE = {"ts": 0.0, "chat_id": None, "data": None}
_SYNC_SNAPSHOT_LOCK = threading.Lock()


def get_antigravity_sync_snapshot(target_chat_id=None, ttl_sec=1.5):
    """Obtiene active_id, current_model, permissions_preset e interactive en 1 sola llamada CDP con cache breve."""
    now = time.time()
    with _SYNC_SNAPSHOT_LOCK:
        if (
            _SYNC_SNAPSHOT_CACHE["data"] is not None
            and _SYNC_SNAPSHOT_CACHE["chat_id"] == target_chat_id
            and (now - _SYNC_SNAPSHOT_CACHE["ts"]) < ttl_sec
        ):
            return _SYNC_SNAPSHOT_CACHE["data"]

    ws_url = _find_antigravity_voice_ws_url(target_chat_id=target_chat_id)
    js_snap = r"""(() => {
        const isVisible = (el) => {
            if (!el) return false;
            const r = el.getBoundingClientRect();
            return r.width > 0 && r.height > 0;
        };

        const pathMatch = (window.location.pathname || '').match(/\/c\/([a-f0-9-]{8,})/i);
        const activeId = pathMatch ? pathMatch[1] : '';

        const modelBtn = document.querySelector('[data-testid="model-selector-trigger"]');
        const currentModel = modelBtn ? (modelBtn.innerText || '').replace(/\s+/g, ' ').trim() : '';

        const permTrig = document.querySelector('[data-testid="permissions-selector-trigger"]');
        const perms = permTrig ? {
            ok: true,
            current: (permTrig.innerText || '').replace(/\s+/g, ' ').trim(),
            aria_label: permTrig.getAttribute('aria-label') || '',
            locked: Boolean(permTrig.disabled || permTrig.getAttribute('aria-disabled') === 'true'),
            options: []
        } : { ok: false, current: '', locked: false, options: [] };

        let interactive = null;
        const qOpts = Array.from(document.querySelectorAll('[data-testid="ask-question-option"]')).filter(isVisible);
        const qHdr = document.querySelector('[data-testid="ask-question-header-text"]');
        if (qOpts.length > 0 || (qHdr && isVisible(qHdr))) {
            const prog = document.querySelector('[data-testid="ask-question-progress"]');
            const writein = document.querySelector('[data-testid="ask-question-writein"]');
            const dismissBtn = document.querySelector('[data-testid="ask-question-dismiss-button"]');
            const multiSelect = qOpts.some(o => Boolean(o.querySelector('input[type="checkbox"]')));
            const cardRoot = (qHdr || qOpts[0]).closest('div[class*="rounded"], form, section') || document.body;
            const submitBtn = Array.from(cardRoot.querySelectorAll('button')).find(b => {
                if (!isVisible(b) || b.disabled) return false;
                const tid = b.getAttribute('data-testid') || '';
                if (tid.includes('dismiss') || tid.includes('collapse')) return false;
                const txt = (b.innerText || '').trim().toLowerCase();
                return ['submit', 'next', 'enviar', 'siguiente', 'confirm', 'continue'].some(k => txt.includes(k));
            });
            interactive = {
                type: 'ask_question',
                question: qHdr ? (qHdr.innerText || '').trim() : 'Pregunta de Antigravity',
                progress: prog ? (prog.innerText || '').trim() : '',
                multi_select: multiSelect,
                has_writein: Boolean(writein && isVisible(writein)),
                has_dismiss: Boolean(dismissBtn && isVisible(dismissBtn)),
                submit_label: submitBtn ? (submitBtn.innerText || '').trim() : '',
                options: qOpts.map((o, idx) => {
                    const inp = o.querySelector('input');
                    const txtEl = o.querySelector('[data-testid="ask-question-option-text"]');
                    return {
                        id: o.getAttribute('data-option-id') || (inp ? inp.value : String(idx)),
                        text: ((txtEl ? txtEl.innerText : o.innerText) || '').replace(/\s+/g, ' ').trim(),
                        checked: Boolean(inp && inp.checked)
                    };
                })
            };
        } else {
            const permCard = document.querySelector('[data-testid="inline-permission-card"]');
            if (permCard && isVisible(permCard)) {
                const badge = permCard.querySelector('[data-testid="inline-permission-badge"]');
                const titleEl = permCard.querySelector('[data-testid="permission-title"], h3, h4');
                const cmdEl = permCard.querySelector('[data-testid="permission-trigger-command"], pre');
                const btns = Array.from(permCard.querySelectorAll('button')).filter(b => isVisible(b) && !b.disabled);
                interactive = {
                    type: 'permission_card',
                    badge: badge ? (badge.innerText || '').trim() : 'Permiso requerido',
                    title: titleEl ? (titleEl.innerText || '').trim() : 'Autorizar accion en Antigravity',
                    command: cmdEl ? (cmdEl.innerText || '').trim().slice(0, 600) : '',
                    actions: btns.map((b, idx) => ({
                        index: idx,
                        label: (b.innerText || b.getAttribute('aria-label') || 'Accion').trim(),
                        testid: b.getAttribute('data-testid') || ''
                    }))
                };
            } else {
                const subApprove = document.querySelector('[data-testid="subagent-approve"]');
                const subDeny = document.querySelector('[data-testid="subagent-deny"]');
                if ((subApprove && isVisible(subApprove)) || (subDeny && isVisible(subDeny))) {
                    const actions = [];
                    if (subApprove && isVisible(subApprove)) actions.push({ index: 0, label: (subApprove.innerText || 'Aprobar').trim(), testid: 'subagent-approve' });
                    if (subDeny && isVisible(subDeny)) actions.push({ index: 1, label: (subDeny.innerText || 'Denegar').trim(), testid: 'subagent-deny' });
                    interactive = {
                        type: 'permission_card',
                        badge: 'Subagente',
                        title: 'Aprobacion de subagente pendiente',
                        command: '',
                        actions: actions
                    };
                } else {
                    const proceedBtn = Array.from(document.querySelectorAll('button')).find(b => {
                        if (!isVisible(b) || b.disabled) return false;
                        const txt = (b.innerText || '').trim();
                        return txt === 'Proceed' || txt === 'Approve Plan';
                    });
                    if (proceedBtn) {
                        interactive = {
                            type: 'plan_proceed',
                            badge: 'Plan listo',
                            title: 'Plan esperando aprobacion para ejecutar',
                            command: '',
                            actions: [{ index: 0, label: (proceedBtn.innerText || 'Proceed').trim(), testid: proceedBtn.getAttribute('data-testid') || '' }]
                        };
                    }
                }
            }
        }

        return {
            active_id: activeId,
            current_model: currentModel,
            permissions_preset: perms,
            antigravity_interactive: interactive
        };
    })()"""

    res = eval_in_antigravity(js_snap, ws_url=ws_url)
    if res is None and ws_url:
        _invalidate_voice_ws_cache(target_chat_id)
        ws_url = _find_antigravity_voice_ws_url(target_chat_id=target_chat_id, bypass_cache=True)
        if ws_url:
            res = eval_in_antigravity(js_snap, ws_url=ws_url)
    if isinstance(res, dict):
        active_id = clean_convo_id(res.get("active_id") or "")
        if not active_id:
            active_id = get_current_antigravity_convo_id(target_chat_id) or ""
        current_model = res.get("current_model") or ""
        perms = res.get("permissions_preset") or {"ok": False, "current": "", "locked": False, "options": []}
        interactive = res.get("antigravity_interactive")
        if not (isinstance(interactive, dict) and interactive.get("type")):
            interactive = None
        snapshot = (active_id, current_model, perms, interactive)
    else:
        snapshot = (
            get_current_antigravity_convo_id(target_chat_id) or "",
            "",
            {"ok": False, "current": "", "locked": False, "options": []},
            None,
        )

    with _SYNC_SNAPSHOT_LOCK:
        _SYNC_SNAPSHOT_CACHE["ts"] = time.time()
        _SYNC_SNAPSHOT_CACHE["chat_id"] = target_chat_id
        _SYNC_SNAPSHOT_CACHE["data"] = snapshot
    return snapshot


def get_antigravity_permissions(open_menu=False, target_chat_id=None):
    """Lee el preset actual de permisos de Antigravity (ej. Turbo) y opcionalmente sus opciones."""
    ws_url = _find_antigravity_voice_ws_url(target_chat_id=target_chat_id)
    js_status = r"""(() => {
        const trig = document.querySelector('[data-testid="permissions-selector-trigger"]');
        if (!trig) return { ok: false };
        const locked = trig.disabled || trig.getAttribute('aria-disabled') === 'true';
        return {
            ok: true,
            current: (trig.innerText || '').replace(/\s+/g, ' ').trim(),
            aria_label: trig.getAttribute('aria-label') || '',
            locked: Boolean(locked)
        };
    })()"""
    st = eval_in_antigravity(js_status, ws_url=ws_url)
    if not isinstance(st, dict) or not st.get("ok"):
        return {"ok": False, "current": "", "locked": False, "options": []}

    options = []
    if open_menu and not st.get("locked"):
        eval_in_antigravity(r"""(() => {
            const trig = document.querySelector('[data-testid="permissions-selector-trigger"]');
            if (trig && trig.getAttribute('aria-expanded') !== 'true') trig.click();
        })()""", ws_url=ws_url)
        time.sleep(0.25)
        js_opts = r"""(() => {
            const menu = document.querySelector('[data-testid="permissions-menu"]');
            const els = Array.from((menu || document).querySelectorAll('[data-testid^="permissions-preset-option-"]'));
            const out = els.map(el => {
                const tid = el.getAttribute('data-testid') || '';
                const lines = (el.innerText || '').split('\n').map(s => s.trim()).filter(Boolean);
                return {
                    id: tid.replace('permissions-preset-option-', ''),
                    testid: tid,
                    label: lines[0] || tid,
                    description: lines.slice(1).join(' '),
                    selected: el.getAttribute('aria-selected') === 'true' || el.getAttribute('data-selected') === 'true' || el.getAttribute('aria-checked') === 'true',
                    disabled: Boolean(el.disabled || el.getAttribute('aria-disabled') === 'true')
                };
            });
            document.dispatchEvent(new KeyboardEvent('keydown', {key: 'Escape', code: 'Escape', bubbles: true}));
            return out;
        })()"""
        opts_res = eval_in_antigravity(js_opts, ws_url=ws_url)
        if isinstance(opts_res, list):
            options = opts_res

    return {
        "ok": True,
        "current": st.get("current", ""),
        "aria_label": st.get("aria_label", ""),
        "locked": bool(st.get("locked", False)),
        "options": options,
    }


def set_antigravity_permission_preset(preset_id_or_label, target_chat_id=None):
    """Cambia el preset de permisos de Antigravity (ej. Turbo) via CDP."""
    st = get_antigravity_permissions(open_menu=False, target_chat_id=target_chat_id)
    if not st.get("ok"):
        return {"success": False, "error": "Selector de permisos no disponible en Antigravity"}
    if st.get("locked"):
        return {"success": False, "locked": True, "current": st.get("current", ""), "error": "No se puede cambiar el modo mientras el agente esta ejecutando"}

    ws_url = _find_antigravity_voice_ws_url(target_chat_id=target_chat_id)
    eval_in_antigravity(r"""(() => {
        const trig = document.querySelector('[data-testid="permissions-selector-trigger"]');
        if (trig && trig.getAttribute('aria-expanded') !== 'true') trig.click();
    })()""", ws_url=ws_url)
    time.sleep(0.25)

    want_json = json.dumps(str(preset_id_or_label or "").strip().lower())
    js_pick = f"""(() => {{
        const want = {want_json};
        const els = Array.from(document.querySelectorAll('[data-testid^="permissions-preset-option-"]'));
        const target = els.find(el => {{
            const tid = (el.getAttribute('data-testid') || '').toLowerCase();
            const txt = (el.innerText || '').toLowerCase();
            return tid === 'permissions-preset-option-' + want || tid.endsWith(want) || txt.includes(want);
        }});
        if (!target) {{
            document.dispatchEvent(new KeyboardEvent('keydown', {{key: 'Escape', code: 'Escape', bubbles: true}}));
            return 'NOT_FOUND';
        }}
        if (target.disabled || target.getAttribute('aria-disabled') === 'true') {{
            document.dispatchEvent(new KeyboardEvent('keydown', {{key: 'Escape', code: 'Escape', bubbles: true}}));
            return 'DISABLED';
        }}
        target.click();
        return 'CLICKED';
    }})()"""
    res = eval_in_antigravity(js_pick, ws_url=ws_url)
    time.sleep(0.25)
    after = get_antigravity_permissions(open_menu=False, target_chat_id=target_chat_id)
    if res != "CLICKED":
        return {"success": False, "current": after.get("current", ""), "error": f"No se pudo cambiar preset ({res})"}
    return {"success": True, "current": after.get("current", ""), "locked": after.get("locked", False)}


def get_antigravity_interactive_state(target_chat_id=None):
    """Detecta preguntas interactivas (ask_question), permisos inline o botones Proceed de Antigravity."""
    ws_url = _find_antigravity_voice_ws_url(target_chat_id=target_chat_id)
    js_probe = r"""(() => {
        const isVisible = (el) => {
            if (!el) return false;
            const r = el.getBoundingClientRect();
            return r.width > 0 && r.height > 0;
        };

        // 1. Pregunta interactiva ask_question
        const qOpts = Array.from(document.querySelectorAll('[data-testid="ask-question-option"]')).filter(isVisible);
        const qHdr = document.querySelector('[data-testid="ask-question-header-text"]');
        if (qOpts.length > 0 || (qHdr && isVisible(qHdr))) {
            const prog = document.querySelector('[data-testid="ask-question-progress"]');
            const writein = document.querySelector('[data-testid="ask-question-writein"]');
            const dismissBtn = document.querySelector('[data-testid="ask-question-dismiss-button"]');
            const multiSelect = qOpts.some(o => Boolean(o.querySelector('input[type="checkbox"]')));
            const cardRoot = (qHdr || qOpts[0]).closest('div[class*="rounded"], form, section') || document.body;
            const submitBtn = Array.from(cardRoot.querySelectorAll('button')).find(b => {
                if (!isVisible(b) || b.disabled) return false;
                const tid = b.getAttribute('data-testid') || '';
                if (tid.includes('dismiss') || tid.includes('collapse')) return false;
                const txt = (b.innerText || '').trim().toLowerCase();
                return ['submit', 'next', 'enviar', 'siguiente', 'confirm', 'continue'].some(k => txt.includes(k));
            });
            return {
                type: 'ask_question',
                question: qHdr ? (qHdr.innerText || '').trim() : 'Pregunta de Antigravity',
                progress: prog ? (prog.innerText || '').trim() : '',
                multi_select: multiSelect,
                has_writein: Boolean(writein && isVisible(writein)),
                has_dismiss: Boolean(dismissBtn && isVisible(dismissBtn)),
                submit_label: submitBtn ? (submitBtn.innerText || '').trim() : '',
                options: qOpts.map((o, idx) => {
                    const inp = o.querySelector('input');
                    const txtEl = o.querySelector('[data-testid="ask-question-option-text"]');
                    return {
                        id: o.getAttribute('data-option-id') || (inp ? inp.value : String(idx)),
                        text: ((txtEl ? txtEl.innerText : o.innerText) || '').replace(/\s+/g, ' ').trim(),
                        checked: Boolean(inp && inp.checked)
                    };
                })
            };
        }

        // 2. Tarjeta de permiso inline o aprobacion de subagente
        const permCard = document.querySelector('[data-testid="inline-permission-card"]');
        if (permCard && isVisible(permCard)) {
            const badge = permCard.querySelector('[data-testid="inline-permission-badge"]');
            const titleEl = permCard.querySelector('[data-testid="permission-title"], h3, h4');
            const cmdEl = permCard.querySelector('[data-testid="permission-trigger-command"], pre');
            const btns = Array.from(permCard.querySelectorAll('button')).filter(b => isVisible(b) && !b.disabled);
            return {
                type: 'permission_card',
                badge: badge ? (badge.innerText || '').trim() : 'Permiso requerido',
                title: titleEl ? (titleEl.innerText || '').trim() : 'Autorizar accion en Antigravity',
                command: cmdEl ? (cmdEl.innerText || '').trim().slice(0, 600) : '',
                actions: btns.map((b, idx) => ({
                    index: idx,
                    label: (b.innerText || b.getAttribute('aria-label') || 'Accion').trim(),
                    testid: b.getAttribute('data-testid') || ''
                }))
            };
        }

        const subApprove = document.querySelector('[data-testid="subagent-approve"]');
        const subDeny = document.querySelector('[data-testid="subagent-deny"]');
        if ((subApprove && isVisible(subApprove)) || (subDeny && isVisible(subDeny))) {
            const actions = [];
            if (subApprove && isVisible(subApprove)) actions.push({ index: 0, label: (subApprove.innerText || 'Aprobar').trim(), testid: 'subagent-approve' });
            if (subDeny && isVisible(subDeny)) actions.push({ index: 1, label: (subDeny.innerText || 'Denegar').trim(), testid: 'subagent-deny' });
            return {
                type: 'permission_card',
                badge: 'Subagente',
                title: 'Aprobacion de subagente pendiente',
                command: '',
                actions: actions
            };
        }

        // 3. Boton Proceed / Approve en artefactos o planes
        const proceedBtn = Array.from(document.querySelectorAll('button')).find(b => {
            if (!isVisible(b) || b.disabled) return false;
            const txt = (b.innerText || '').trim();
            return txt === 'Proceed' || txt === 'Approve Plan';
        });
        if (proceedBtn) {
            return {
                type: 'plan_proceed',
                badge: 'Plan listo',
                title: 'Plan esperando aprobacion para ejecutar',
                command: '',
                actions: [{ index: 0, label: (proceedBtn.innerText || 'Proceed').trim(), testid: proceedBtn.getAttribute('data-testid') || '' }]
            };
        }

        return null;
    })()"""
    res = eval_in_antigravity(js_probe, ws_url=ws_url)
    return res if isinstance(res, dict) and res.get("type") else None


def reply_antigravity_interactive(payload, target_chat_id=None):
    """Responde una pregunta ask_question, tarjeta de permiso o plan Proceed en Antigravity via CDP."""
    if not isinstance(payload, dict):
        return {"success": False, "error": "Payload invalido"}
    ws_url = _find_antigravity_voice_ws_url(target_chat_id=target_chat_id)
    itype = str(payload.get("type") or "").strip()

    if itype == "ask_question":
        action = str(payload.get("action") or "").strip()
        if action == "dismiss":
            r = eval_in_antigravity(r"""(() => {
                const btn = document.querySelector('[data-testid="ask-question-dismiss-button"]');
                if (!btn) return 'NO_DISMISS_BTN';
                btn.click();
                return 'DISMISSED';
            })()""", ws_url=ws_url)
            return {"success": r == "DISMISSED", "result": r}

        writein_text = str(payload.get("writein_text") or "").strip()
        if writein_text:
            txt_json = json.dumps(writein_text)
            r = eval_in_antigravity(f"""(() => {{
                const inp = document.querySelector('[data-testid="ask-question-writein"]');
                if (!inp) return 'NO_WRITEIN';
                inp.focus();
                const setter = Object.getOwnPropertyDescriptor(window.HTMLInputElement.prototype, 'value')?.set
                    || Object.getOwnPropertyDescriptor(window.HTMLTextAreaElement.prototype, 'value')?.set;
                if (setter) setter.call(inp, {txt_json});
                else inp.value = {txt_json};
                inp.dispatchEvent(new Event('input', {{ bubbles: true }}));
                inp.dispatchEvent(new Event('change', {{ bubbles: true }}));
                inp.dispatchEvent(new KeyboardEvent('keydown', {{ key: 'Enter', code: 'Enter', keyCode: 13, which: 13, bubbles: true }}));
                return 'SUBMITTED_WRITEIN';
            }})()""", ws_url=ws_url)
            return {"success": r == "SUBMITTED_WRITEIN", "result": r}

        option_ids = payload.get("option_ids")
        if not isinstance(option_ids, list):
            single_id = payload.get("option_id")
            option_ids = [str(single_id)] if single_id is not None else []
        opts_json = json.dumps([str(x) for x in option_ids if x is not None])
        r = eval_in_antigravity(f"""(() => {{
            const wanted = {opts_json};
            if (!wanted.length) return 'NO_OPTIONS';
            const allOpts = Array.from(document.querySelectorAll('[data-testid="ask-question-option"]'));
            let clicked = 0;
            for (const id of wanted) {{
                const opt = allOpts.find(o => o.getAttribute('data-option-id') === id || o.querySelector('input')?.value === id);
                if (opt) {{
                    const inp = opt.querySelector('input');
                    if (inp) inp.click();
                    else opt.click();
                    clicked += 1;
                }}
            }}
            if (!clicked) return 'OPTION_NOT_FOUND';
            const cardRoot = allOpts[0].closest('div[class*="rounded"], form, section') || document.body;
            setTimeout(() => {{
                const submitBtn = Array.from(cardRoot.querySelectorAll('button')).find(b => {{
                    if (b.disabled) return false;
                    const tid = b.getAttribute('data-testid') || '';
                    if (tid.includes('dismiss') || tid.includes('collapse')) return false;
                    const txt = (b.innerText || '').trim().toLowerCase();
                    return ['submit', 'next', 'enviar', 'siguiente', 'confirm', 'continue'].some(k => txt.includes(k));
                }});
                if (submitBtn) submitBtn.click();
            }}, 120);
            return 'CLICKED_' + clicked;
        }})()""", ws_url=ws_url)
        return {"success": isinstance(r, str) and r.startswith("CLICKED_"), "result": r}

    # permission_card o plan_proceed
    btn_tid = str(payload.get("testid") or "").strip()
    btn_label = str(payload.get("label") or "").strip()
    action_idx = payload.get("action_index")
    tid_json = json.dumps(btn_tid)
    lbl_json = json.dumps(btn_label.lower())
    idx_val = int(action_idx) if action_idx is not None else -1

    r = eval_in_antigravity(f"""(() => {{
        const tid = {tid_json};
        const lbl = {lbl_json};
        const idx = {idx_val};
        if (tid) {{
            const byTid = document.querySelector('[data-testid="' + tid.replace(/"/g, '') + '"]');
            if (byTid && !byTid.disabled) {{ byTid.click(); return 'CLICKED_TID'; }}
        }}
        const permCard = document.querySelector('[data-testid="inline-permission-card"]');
        if (permCard) {{
            const btns = Array.from(permCard.querySelectorAll('button')).filter(b => {{
                const rc = b.getBoundingClientRect();
                return rc.width > 0 && rc.height > 0 && !b.disabled;
            }});
            if (idx >= 0 && idx < btns.length) {{ btns[idx].click(); return 'CLICKED_IDX'; }}
            if (lbl) {{
                const byLbl = btns.find(b => (b.innerText || b.getAttribute('aria-label') || '').trim().toLowerCase() === lbl);
                if (byLbl) {{ byLbl.click(); return 'CLICKED_LBL'; }}
            }}
        }}
        if (lbl) {{
            const proceedBtn = Array.from(document.querySelectorAll('button')).find(b => {{
                const rc = b.getBoundingClientRect();
                return rc.width > 0 && rc.height > 0 && !b.disabled && (b.innerText || '').trim().toLowerCase() === lbl;
            }});
            if (proceedBtn) {{ proceedBtn.click(); return 'CLICKED_PROCEED'; }}
        }}
        return 'BTN_NOT_FOUND';
    }})()""", ws_url=ws_url)
    return {"success": isinstance(r, str) and r.startswith("CLICKED_"), "result": r}


async def handle_get_antigravity_permissions(request):
    try:
        open_menu = request.query.get("options", "").strip() == "1"
        chat_id = request.query.get("chat_id", "").strip() or None
        if is_remote_pc_active():
            rem_ip = get_active_pc_ip()
            q_parts = []
            if open_menu:
                q_parts.append("options=1")
            if chat_id:
                q_parts.append(f"chat_id={urllib.parse.quote(chat_id)}")
            qs = "/api/antigravity/permissions" + (("?" + "&".join(q_parts)) if q_parts else "")
            rem_res = await asyncio.to_thread(remote_api_request, rem_ip, qs, "GET")
            if isinstance(rem_res, dict) and not rem_res.get("_proxy_error"):
                return web.json_response(rem_res)
        res = await asyncio.to_thread(get_antigravity_permissions, open_menu, chat_id)
        return web.json_response(res)
    except Exception as e:
        return web.json_response({"ok": False, "error": str(e)}, status=500)


async def handle_set_antigravity_permissions(request):
    try:
        body = await request.json()
        preset = str((body or {}).get("preset") or (body or {}).get("id") or "").strip()
        chat_id = str((body or {}).get("chat_id") or "").strip() or None
        if is_remote_pc_active():
            rem_ip = get_active_pc_ip()
            rem_res = await asyncio.to_thread(remote_api_request, rem_ip, "/api/antigravity/permissions", "POST", body)
            if isinstance(rem_res, dict) and not rem_res.get("_proxy_error"):
                return web.json_response(rem_res)
        res = await asyncio.to_thread(set_antigravity_permission_preset, preset, chat_id)
        return web.json_response(res)
    except Exception as e:
        return web.json_response({"success": False, "error": str(e)}, status=500)


async def handle_get_antigravity_interactive(request):
    try:
        chat_id = request.query.get("chat_id", "").strip() or None
        if is_remote_pc_active():
            rem_ip = get_active_pc_ip()
            rem_res = await asyncio.to_thread(remote_api_request, rem_ip, "/api/antigravity/interactive", "GET")
            if isinstance(rem_res, dict) and not rem_res.get("_proxy_error"):
                return web.json_response(rem_res)
        state = await asyncio.to_thread(get_antigravity_interactive_state, chat_id)
        return web.json_response({"ok": True, "interactive": state})
    except Exception as e:
        return web.json_response({"ok": False, "interactive": None, "error": str(e)}, status=500)


async def handle_reply_antigravity_interactive(request):
    try:
        body = await request.json()
        chat_id = str((body or {}).get("chat_id") or "").strip() or None
        if is_remote_pc_active():
            rem_ip = get_active_pc_ip()
            rem_res = await asyncio.to_thread(remote_api_request, rem_ip, "/api/antigravity/interactive/reply", "POST", body)
            if isinstance(rem_res, dict) and not rem_res.get("_proxy_error"):
                return web.json_response(rem_res)
        res = await asyncio.to_thread(reply_antigravity_interactive, body, chat_id)
        return web.json_response(res)
    except Exception as e:
        return web.json_response({"success": False, "error": str(e)}, status=500)


async def handle_antigravity_slash(request):
    try:
        body = await request.json()
        cmd = str((body or {}).get("command") or "").strip()
        args_txt = str((body or {}).get("args") or "").strip()
        chat_id = str((body or {}).get("chat_id") or "").strip() or None
        if not re.match(r"^/[a-zA-Z0-9_-]{1,32}$", cmd):
            return web.json_response({"success": False, "error": "Comando slash invalido"}, status=400)
        full_prompt = f"{cmd} {args_txt}".strip() if args_txt else cmd
        if is_remote_pc_active():
            rem_ip = get_active_pc_ip()
            rem_res = await asyncio.to_thread(remote_api_request, rem_ip, "/api/antigravity/slash", "POST", body)
            if isinstance(rem_res, dict) and not rem_res.get("_proxy_error"):
                return web.json_response(rem_res)
        ok = await asyncio.to_thread(send_to_antigravity_ide, full_prompt, chat_id)
        return web.json_response({"success": bool(ok), "command": full_prompt})
    except Exception as e:
        return web.json_response({"success": False, "error": str(e)}, status=500)


FREEFALL_CONSENT_FILE = os.path.join(DEFAULT_CONFIG_DIR, "freefall_drive_consent.json")


def get_freefall_drive_state():
    try:
        if not os.path.exists(FREEFALL_CONSENT_FILE):
            return {"drive_enabled": False, "updated_at": 0.0, "source": "default"}
        with open(FREEFALL_CONSENT_FILE, "r", encoding="utf-8") as f:
            data = json.load(f)
        if not isinstance(data, dict):
            return {"drive_enabled": False, "updated_at": 0.0, "source": "invalid"}
        return {
            "drive_enabled": data.get("drive_enabled") is True,
            "updated_at": float(data.get("updated_at") or 0.0),
            "source": str(data.get("source") or data.get("revoked_by") or ""),
        }
    except Exception:
        return {"drive_enabled": False, "updated_at": 0.0, "source": "error"}


def set_freefall_drive_state(enabled: bool, source: str = "tars_ui"):
    payload = {
        "drive_enabled": bool(enabled),
        "source": str(source),
        "updated_at": time.time(),
    }
    _write_json_atomic(FREEFALL_CONSENT_FILE, payload, mode=0o600, indent=2, trailing_newline=True)
    return payload


async def handle_get_freefall_status(request):
    try:
        st = get_freefall_drive_state()
        return web.json_response({"ok": True, **st})
    except Exception as e:
        return web.json_response({"ok": False, "drive_enabled": False, "error": str(e)}, status=500)


async def handle_set_freefall_mode(request):
    try:
        body = await request.json()
        if not isinstance(body, dict):
            body = {}
        if "drive_enabled" in body:
            enabled = bool(body.get("drive_enabled"))
        elif "mode" in body:
            mode_val = str(body.get("mode") or "").strip().lower()
            if mode_val not in ("drive", "dry-run"):
                return web.json_response({"success": False, "error": "Modo invalido (use drive o dry-run)"}, status=400)
            enabled = mode_val == "drive"
        else:
            return web.json_response({"success": False, "error": "Falta drive_enabled o mode"}, status=400)
        st = set_freefall_drive_state(enabled, source="tars_ui")
        return web.json_response({"success": True, "mode": "drive" if st["drive_enabled"] else "dry-run", **st})
    except Exception as e:
        return web.json_response({"success": False, "error": str(e)}, status=500)


NTFY_TOPIC = os.environ.get("TARS_NTFY_TOPIC", "").strip()
NTFY_URL = os.environ.get("TARS_NTFY_URL", "https://ntfy.sh").rstrip("/")
NTFY_TOKEN = os.environ.get("TARS_NTFY_TOKEN", "").strip()
VAPID_FILE = os.path.join(DEFAULT_CONFIG_DIR, "vapid_keys.json")
SUBSCRIPTIONS_FILE = os.path.join(DEFAULT_CONFIG_DIR, "push_subscriptions.json")
_PUSH_SUBS_LOCK = threading.Lock()
LAST_NOTIFIED_STEP = {"idx": 0}

def get_vapid_keys():
    try:
        if os.path.exists(VAPID_FILE):
            with open(VAPID_FILE, "r") as f:
                data = json.load(f)
                if data.get("public_key") and data.get("private_pem"):
                    return data
    except Exception:
        pass

    # Generar llaves VAPID automáticamente si no existen para que WebPush funcione sin configuración manual
    try:
        import base64
        from py_vapid import Vapid
        from cryptography.hazmat.primitives import serialization
        v = Vapid()
        v.generate_keys()
        priv = v.private_pem().decode("utf-8")
        raw_pub = v.public_key.public_bytes(
            serialization.Encoding.X962,
            serialization.PublicFormat.UncompressedPoint
        )
        pub_b64 = base64.urlsafe_b64encode(raw_pub).decode("ascii").rstrip("=")
        data = {"private_pem": priv, "public_key": pub_b64}
        _write_secret_file(VAPID_FILE, json.dumps(data, indent=2))
        print("[TARS Web] Par de llaves VAPID autogenerado para WebPush.")
        return data
    except Exception as e:
        print(f"[TARS Web] No se pudieron autogenerar llaves VAPID: {e}")
    return {}

def send_web_push_all(title, body, url="/", tag="tars-msg-latest"):
    clean_body = clean_text_for_speech(body)[:240] if body else "Nuevo mensaje de Antigravity."
    # 1. Enviar Web Push nativo (FCM / Chrome Android con pestaña cerrada)
    try:
        import base64
        from py_vapid import Vapid01
        from pywebpush import webpush, WebPushException
        keys = get_vapid_keys()
        priv_pem = keys.get("private_pem")
        if priv_pem and os.path.exists(SUBSCRIPTIONS_FILE):
            v = Vapid01.from_pem(priv_pem.encode("utf-8"))
            raw_priv = base64.urlsafe_b64encode(
                v.private_key.private_numbers().private_value.to_bytes(32, "big")
            ).decode("ascii").rstrip("=")
            with _PUSH_SUBS_LOCK:
                with open(SUBSCRIPTIONS_FILE, "r", encoding="utf-8") as f:
                    subs = json.load(f)
            if not isinstance(subs, list):
                subs = []
            payload = json.dumps({
                "title": title,
                "body": clean_body,
                "url": url,
                "tag": tag,
                "voice_muted": get_mobile_voice_muted(),
                "ts": int(time.time() * 1000)
            })
            expired_endpoints = set()
            for sub in subs:
                try:
                    webpush(
                        subscription_info=sub,
                        data=payload,
                        vapid_private_key=raw_priv,
                        vapid_claims={"sub": "mailto:" + os.environ.get("TARS_VAPID_EMAIL", "user@example.com")},
                        ttl=3600
                    )
                except WebPushException as ex:
                    if ex.response is not None and ex.response.status_code in (404, 410):
                        ep = sub.get("endpoint") if isinstance(sub, dict) else None
                        if ep:
                            expired_endpoints.add(ep)
                except Exception as e:
                    print(f"[TARS Web] Error WebPush individual: {e}")
            if expired_endpoints:
                with _PUSH_SUBS_LOCK:
                    cur_subs = subs
                    if os.path.exists(SUBSCRIPTIONS_FILE):
                        try:
                            with open(SUBSCRIPTIONS_FILE, "r", encoding="utf-8") as f:
                                cur_subs = json.load(f)
                        except Exception:
                            cur_subs = subs
                    valid_subs = [s for s in cur_subs if isinstance(s, dict) and s.get("endpoint") not in expired_endpoints]
                    _write_json_atomic(SUBSCRIPTIONS_FILE, valid_subs, mode=0o600)
    except Exception as e:
        print(f"[TARS Web] Error general en WebPush: {e}")

    # 2. Enviar a ntfy SOLO si el usuario configuro explicitamente TARS_NTFY_TOPIC (nunca usar topic publico hardcodeado)
    if NTFY_TOPIC:
        try:
            ascii_title = title.encode("ascii", errors="ignore").decode("ascii").strip() or "TARS - Antigravity"
            ntfy_headers = {
                "Title": ascii_title,
                "Priority": "high",
                "Tags": "robot,speech_balloon"
            }
            if NTFY_TOKEN:
                ntfy_headers["Authorization"] = f"Bearer {NTFY_TOKEN}"
            req = urllib.request.Request(
                f"{NTFY_URL}/{_url_quote(NTFY_TOPIC)}",
                data=clean_body.encode("utf-8"),
                headers=ntfy_headers,
                method="POST"
            )
            with urllib.request.urlopen(req, timeout=3) as _resp:
                _resp.read()
        except Exception as e:
            print(f"[TARS Web] Error enviando push ntfy: {e}")

async def handle_vapid_public_key(request):
    keys = get_vapid_keys()
    return web.json_response({"public_key": keys.get("public_key", "")})

async def handle_push_subscribe(request):
    try:
        sub = await request.json()
        if not isinstance(sub, dict) or "endpoint" not in sub:
            return web.json_response({"success": False, "error": "Invalid subscription"}, status=400)
        def _save_sub():
            with _PUSH_SUBS_LOCK:
                subs = []
                if os.path.exists(SUBSCRIPTIONS_FILE):
                    try:
                        with open(SUBSCRIPTIONS_FILE, "r", encoding="utf-8") as f:
                            subs = json.load(f)
                        if not isinstance(subs, list):
                            subs = []
                    except Exception:
                        subs = []
                subs = [s for s in subs if isinstance(s, dict) and s.get("endpoint") != sub.get("endpoint")]
                subs.append(sub)
                _write_json_atomic(SUBSCRIPTIONS_FILE, subs, mode=0o600)
                return len(subs)
        count = await asyncio.to_thread(_save_sub)
        print(f"[TARS Web] Celular suscripto a Web Push (total={count})")
        return web.json_response({"success": True, "count": count})
    except Exception as e:
        return web.json_response({"success": False, "error": str(e)}, status=500)

async def handle_push_unsubscribe(request):
    try:
        sub = await request.json()
        if not isinstance(sub, dict) or "endpoint" not in sub:
            return web.json_response({"success": False, "error": "Invalid subscription"}, status=400)
        endpoint = sub["endpoint"]
        def _remove_sub():
            with _PUSH_SUBS_LOCK:
                subs = []
                if os.path.exists(SUBSCRIPTIONS_FILE):
                    try:
                        with open(SUBSCRIPTIONS_FILE, "r", encoding="utf-8") as f:
                            subs = json.load(f)
                        if not isinstance(subs, list):
                            subs = []
                    except Exception:
                        subs = []
                subs = [s for s in subs if isinstance(s, dict) and s.get("endpoint") != endpoint]
                _write_json_atomic(SUBSCRIPTIONS_FILE, subs, mode=0o600)
                return len(subs)
        count = await asyncio.to_thread(_remove_sub)
        print(f"[TARS Web] Celular desuscripto de Web Push (total={count})")
        return web.json_response({"success": True, "count": count})
    except Exception as e:
        return web.json_response({"success": False, "error": str(e)}, status=500)

async def handle_sw(request):
    sw_path = os.path.join(WEB_DIR, "sw.js")
    if os.path.exists(sw_path):
        return web.FileResponse(sw_path, headers={
            "Content-Type": "application/javascript",
            "Service-Worker-Allowed": "/",
            "Cache-Control": "no-cache"
        })
    return web.Response(text="SW no encontrado", status=404)

async def handle_test_notify(request):
    delay = 0.0
    try:
        body = await request.json()
        raw_delay = float((body or {}).get("delay", 0))
        if raw_delay == raw_delay:  # descartar NaN
            delay = max(0.0, min(60.0, raw_delay))
    except Exception:
        delay = 0.0

    async def _delayed_push():
        if delay > 0:
            await asyncio.sleep(delay)
        await asyncio.to_thread(
            send_web_push_all,
            "TARS - Antigravity",
            "¡Hola! Esta notificación llegó en segundo plano con la pestaña cerrada, igual que un mensaje de WhatsApp."
        )

    asyncio.create_task(_delayed_push())
    return web.json_response({"success": True, "topic": NTFY_TOPIC, "delay": delay})

async def handle_manifest(request):
    manifest_path = os.path.join(WEB_DIR, "manifest.json")
    if os.path.exists(manifest_path):
        return web.FileResponse(manifest_path, headers={"Content-Type": "application/manifest+json"})
    return web.Response(text="Manifest no encontrado", status=404)

async def handle_tunnel_url(request):
    tunnel_url = ""
    try:
        if os.path.exists("/tmp/cloudflared.log"):
            with open("/tmp/cloudflared.log", "r") as f:
                content = f.read()
            m = re.search(r"https://[-a-z0-9.]*\.trycloudflare\.com", content)
            if m:
                tunnel_url = m.group(0)
    except Exception:
        pass
    return web.json_response({"tunnel_url": tunnel_url})

async def handle_cancel(request):
    global LAST_CANCEL_TIMESTAMP
    LAST_CANCEL_TIMESTAMP = time.time()
    if is_remote_pc_active():
        rem_ip = get_active_pc_ip()
        rem_res = await asyncio.to_thread(remote_api_request, rem_ip, "/api/cancel", "POST", {})
        if isinstance(rem_res, dict) and not rem_res.get("_proxy_error"):
            return web.json_response(rem_res)
    # Cerebro OpenCode: interrumpe los turnos corriendo en el puente (M3)
    if get_cerebro() == "opencode":
        res = await asyncio.to_thread(cancelar_puente_todos)
        return web.json_response(res)
    res = await asyncio.to_thread(cancel_antigravity_ide)
    return web.json_response(res)

async def handle_integraciones_estado(request):
    try:
        def _read_estado():
            luces_inst = ControlLucesTuya() if ControlLucesTuya else None
            heladera_inst = AmigosHeladera() if AmigosHeladera else None
            return {
                "ok": True,
                "luces": luces_inst.get_estado() if luces_inst else {},
                "heladera": heladera_inst.listar_inventario() if heladera_inst else {}
            }
        return web.json_response(await asyncio.to_thread(_read_estado))
    except Exception as e:
        return web.json_response({"ok": False, "error": str(e)}, status=500)

async def handle_integraciones_luces(request):
    if not ControlLucesTuya:
        return web.json_response({"ok": False, "error": "Modulo de luces no disponible"}, status=500)
    try:
        data = await request.json() if request.can_read_body else {}
        if not isinstance(data, dict):
            data = {}
        accion = data.get("accion", "estado")
        def _run_luces():
            luces = ControlLucesTuya()
            if accion == "encender":
                return luces.encender(data.get("dispositivo"))
            elif accion == "apagar":
                return luces.apagar(data.get("dispositivo"))
            elif accion == "brillo":
                return luces.set_brillo(int(data.get("valor", 100)), data.get("dispositivo"))
            elif accion == "color":
                return luces.set_color(str(data.get("color", "calido")), data.get("dispositivo"))
            return luces.get_estado()
        res = await asyncio.to_thread(_run_luces)
        return web.json_response(res)
    except Exception as e:
        return web.json_response({"ok": False, "error": str(e)}, status=400)

async def handle_integraciones_heladera(request):
    if not AmigosHeladera:
        return web.json_response({"ok": False, "error": "Modulo de heladera no disponible"}, status=500)
    try:
        data = (await request.json() if request.can_read_body else {}) if request.method != "GET" else {}
        if not isinstance(data, dict):
            data = {}
        def _run_heladera():
            heladera = AmigosHeladera()
            if request.method == "GET":
                return heladera.listar_inventario()
            accion = data.get("accion", "listar")
            if accion == "recetas":
                return heladera.sugerir_recetas()
            elif accion == "agregar":
                return heladera.agregar_item(str(data.get("item", "")), str(data.get("cantidad", "1 unidad")))
            elif accion == "quitar":
                return heladera.quitar_item(str(data.get("item", "")))
            return heladera.listar_inventario()
        res = await asyncio.to_thread(_run_heladera)
        return web.json_response(res)
    except Exception as e:
        return web.json_response({"ok": False, "error": str(e)}, status=400)

_VOICE_WS_CACHE_LOCK = threading.Lock()
_VOICE_WS_CACHE = {}  # target_chat_id -> (monotonic_ts, ws_url)


def _invalidate_voice_ws_cache(target_chat_id=None):
    with _VOICE_WS_CACHE_LOCK:
        _VOICE_WS_CACHE.pop(target_chat_id, None)


def _find_antigravity_voice_ws_url(target_chat_id=None, bypass_cache=False):
    """Busca entre todos los targets CDP de Antigravity el que corresponda al chat_id o tenga Voice Mode."""
    now = time.monotonic()
    if not bypass_cache:
        with _VOICE_WS_CACHE_LOCK:
            cached = _VOICE_WS_CACHE.get(target_chat_id)
            if cached and (now - cached[0]) < 5.0 and cached[1]:
                return cached[1]

    targets = get_all_devtools_page_targets()
    fallback_url = None
    js_probe = """(() => {
        const active = Boolean(document.querySelector('[data-testid="voice-call-controls"], [data-testid="voice-dock"], [data-testid="voice-call-end"], [data-testid="voice-end-button"], [data-testid="voice-dock-end"], button[aria-label="End Voice mode"]'));
        const startBtn = document.querySelector('[data-testid="voice-start-button"], button[aria-label="Start Voice mode"]');
        return { active: active, can_start: Boolean(startBtn && !startBtn.disabled), has_start: Boolean(startBtn) };
    })()"""
    chosen = None
    if target_chat_id:
        for t in targets:
            url = t.get("url", "")
            ws_url = t.get("webSocketDebuggerUrl")
            if ws_url and target_chat_id in url:
                res = eval_in_antigravity(js_probe, ws_url=ws_url)
                if isinstance(res, dict) and (res.get("active") or res.get("has_start")):
                    chosen = ws_url
                    break
                if not fallback_url:
                    fallback_url = ws_url
    if not chosen:
        for t in targets:
            title = t.get("title", "")
            url = t.get("url", "")
            ws_url = t.get("webSocketDebuggerUrl")
            if not ws_url:
                continue
            if "Antigravity" in title or "127.0.0.1" in url:
                if not fallback_url:
                    fallback_url = ws_url
                res = eval_in_antigravity(js_probe, ws_url=ws_url)
                if isinstance(res, dict) and (res.get("active") or res.get("has_start")):
                    chosen = ws_url
                    break
    result_url = chosen or fallback_url or get_devtools_ws_url()
    if result_url:
        with _VOICE_WS_CACHE_LOCK:
            _VOICE_WS_CACHE[target_chat_id] = (time.monotonic(), result_url)
            if len(_VOICE_WS_CACHE) > 32:
                _VOICE_WS_CACHE.clear()
    return result_url

def antigravity_voice_call_status(target_chat_id=None):
    """Consulta via CDP el estado actual de Voice Mode en Antigravity."""
    js = """(() => {
        const controls = document.querySelector('[data-testid="voice-call-controls"], [data-testid="voice-dock"]');
        const endBtn = document.querySelector('[data-testid="voice-call-end"], [data-testid="voice-end-button"], [data-testid="voice-dock-end"], button[aria-label="End Voice mode"]');
        const startBtn = document.querySelector('[data-testid="voice-start-button"], button[aria-label="Start Voice mode"]');
        const muteBtn = document.querySelector('[data-testid="voice-mute-button"], [data-testid="voice-dock-mute"]');
        const agentMuteBtn = document.querySelector('[data-testid="voice-call-agent-mute"]');
        const timerEl = document.querySelector('[data-testid="voice-call-controls"] [role="timer"], [data-testid="voice-dock"] [role="timer"]');
        const speakerEl = document.querySelector('[data-testid="live-turn-speaker"]');
        const warnEl = document.querySelector('[data-testid="voice-mic-warning"], [data-testid="voice-error-tip"]');
        const active = Boolean(controls || endBtn);
        return {
            active: active,
            can_start: Boolean(startBtn && !startBtn.disabled),
            mic_muted: muteBtn ? (muteBtn.getAttribute('aria-pressed') === 'true') : false,
            agent_muted: agentMuteBtn ? (agentMuteBtn.getAttribute('aria-pressed') === 'true') : false,
            timer: timerEl ? (timerEl.innerText || '').trim() : '',
            speaker: speakerEl ? (speakerEl.getAttribute('data-speaker') || '') : '',
            warning: warnEl ? (warnEl.innerText || '').trim() : ''
        };
    })()"""
    ws_url = _find_antigravity_voice_ws_url(target_chat_id=target_chat_id)
    res = eval_in_antigravity(js, ws_url=ws_url)
    if not isinstance(res, dict):
        return {
            "ok": False,
            "active": False,
            "can_start": False,
            "error": "No se encontro conexion CDP con Antigravity"
        }
    return {
        "ok": True,
        "active": bool(res.get("active", False)),
        "can_start": bool(res.get("can_start", False)),
        "mic_muted": bool(res.get("mic_muted", False)),
        "agent_muted": bool(res.get("agent_muted", False)),
        "timer": res.get("timer") or "",
        "speaker": res.get("speaker") or "",
        "warning": res.get("warning") or ""
    }

def antigravity_voice_call_start(target_chat_id=None):
    """Inicia Voice Mode en Antigravity via CDP haciendo click en voice-start-button."""
    status = antigravity_voice_call_status(target_chat_id=target_chat_id)
    if not status.get("ok"):
        return {"success": False, **status}
    if status.get("active"):
        return {"success": True, "already_active": True, **status}

    js_click = """(() => {
        const btn = document.querySelector('[data-testid="voice-start-button"], button[aria-label="Start Voice mode"]');
        if (!btn) return 'NO_START_BTN';
        if (btn.disabled) return 'START_BTN_DISABLED';
        btn.click();
        return 'CLICKED';
    })()"""
    ws_url = _find_antigravity_voice_ws_url(target_chat_id=target_chat_id)
    click_res = eval_in_antigravity(js_click, ws_url=ws_url)
    if click_res != "CLICKED":
        return {
            "success": False,
            "ok": False,
            "active": False,
            "error": f"No se pudo iniciar Voice Mode ({click_res})"
        }

    for _ in range(10):
        time.sleep(0.25)
        status = antigravity_voice_call_status(target_chat_id=target_chat_id)
        if status.get("active"):
            return {"success": True, **status}

    return {
        "success": False,
        "ok": status.get("ok", False),
        "active": bool(status.get("active", False)),
        "error": "Voice Mode no confirmo estado activo a tiempo"
    }

def antigravity_voice_call_stop(target_chat_id=None):
    """Detiene Voice Mode en Antigravity via CDP haciendo click en voice-call-end."""
    status = antigravity_voice_call_status(target_chat_id=target_chat_id)
    if not status.get("ok"):
        return {"success": False, **status}
    if not status.get("active"):
        return {"success": True, "already_inactive": True, **status}

    js_click = """(() => {
        const endBtn = document.querySelector('[data-testid="voice-call-end"], [data-testid="voice-end-button"], [data-testid="voice-dock-end"], button[aria-label="End Voice mode"]');
        if (!endBtn) return 'NO_END_BTN';
        if (endBtn.disabled) return 'END_BTN_DISABLED';
        endBtn.click();
        return 'CLICKED';
    })()"""
    ws_url = _find_antigravity_voice_ws_url(target_chat_id=target_chat_id)
    click_res = eval_in_antigravity(js_click, ws_url=ws_url)
    if click_res != "CLICKED":
        return {
            "success": False,
            "ok": False,
            "active": True,
            "error": f"No se pudo detener Voice Mode ({click_res})"
        }

    for _ in range(10):
        time.sleep(0.25)
        status = antigravity_voice_call_status(target_chat_id=target_chat_id)
        if status.get("ok") and not status.get("active"):
            return {"success": True, **status}

    return {
        "success": False,
        "ok": status.get("ok", False),
        "active": bool(status.get("active", True)),
        "error": "Voice Mode no confirmo cierre a tiempo"
    }

async def handle_voice_call_status(request):
    try:
        if is_remote_pc_active():
            rem_ip = get_active_pc_ip()
            rem_res = await asyncio.to_thread(remote_api_request, rem_ip, "/api/voice_call/status", "GET")
            if isinstance(rem_res, dict) and not rem_res.get("_proxy_error"):
                return web.json_response(rem_res)
        target_chat_id = request.query.get("chat_id", "").strip() or None
        res = await asyncio.to_thread(antigravity_voice_call_status, target_chat_id)
        return web.json_response(res)
    except Exception as e:
        return web.json_response({"ok": False, "active": False, "error": str(e)}, status=500)

async def handle_voice_call_start(request):
    try:
        body = {}
        if request.can_read_body:
            try:
                parsed = await request.json()
                if isinstance(parsed, dict):
                    body = parsed
            except Exception:
                body = {}
        if is_remote_pc_active():
            rem_ip = get_active_pc_ip()
            rem_res = await asyncio.to_thread(remote_api_request, rem_ip, "/api/voice_call/start", "POST", body)
            if isinstance(rem_res, dict) and not rem_res.get("_proxy_error"):
                return web.json_response(rem_res)
        target_chat_id = body.get("chat_id") or request.query.get("chat_id", "").strip() or None
        res = await asyncio.to_thread(antigravity_voice_call_start, target_chat_id)
        return web.json_response(res)
    except Exception as e:
        return web.json_response({"success": False, "ok": False, "active": False, "error": str(e)}, status=500)

async def handle_voice_call_stop(request):
    try:
        body = {}
        if request.can_read_body:
            try:
                parsed = await request.json()
                if isinstance(parsed, dict):
                    body = parsed
            except Exception:
                body = {}
        if is_remote_pc_active():
            rem_ip = get_active_pc_ip()
            rem_res = await asyncio.to_thread(remote_api_request, rem_ip, "/api/voice_call/stop", "POST", body)
            if isinstance(rem_res, dict) and not rem_res.get("_proxy_error"):
                return web.json_response(rem_res)
        target_chat_id = body.get("chat_id") or request.query.get("chat_id", "").strip() or None
        res = await asyncio.to_thread(antigravity_voice_call_stop, target_chat_id)
        return web.json_response(res)
    except Exception as e:
        return web.json_response({"success": False, "ok": False, "active": False, "error": str(e)}, status=500)

_voice_call_ws_lock = None
_active_voice_call_ws = None


async def handle_ws_voice_call(request):
    global _active_voice_call_ws, _voice_call_ws_lock
    if _voice_call_ws_lock is None:
        _voice_call_ws_lock = asyncio.Lock()
    if not is_request_authenticated(request):
        return web.json_response({"ok": False, "error": "No autorizado"}, status=401)
    if PipeWireVoiceBridge is None:
        return web.json_response(
            {"ok": False, "error": "PipeWireVoiceBridge no disponible"},
            status=503,
        )

    ws = web.WebSocketResponse(heartbeat=20.0)
    await ws.prepare(request)
    target_chat_id = request.query.get("chat_id", "").strip() or None
    print(f"[TARS VoiceCall] Cliente WebSocket conectado en /ws/voice_call (chat_id={target_chat_id})")

    prev_ws = _active_voice_call_ws
    if prev_ws is not None and not prev_ws.closed:
        print("[TARS VoiceCall] Cerrando sesion WebSocket previa antes de iniciar nueva llamada")
        try:
            await prev_ws.close(code=1000, message=b"Replaced by new call")
        except Exception:
            pass

    async with _voice_call_ws_lock:
        _active_voice_call_ws = ws
        bridge = PipeWireVoiceBridge()
        speaker_task = None
        mic_task = None
        reroute_task = None
        monitor_task = None
        voice_started = False
        ended_by_antigravity = False

        async def _forward_speaker_to_ws():
            stream = bridge.iter_speaker_stream()
            logged_audio = 0
            try:
                async for chunk in stream:
                    if not chunk:
                        continue
                    if ws.closed:
                        break
                    if logged_audio < 5 and any(chunk):
                        logged_audio += 1
                        print(f"[TARS VoiceCall] Enviando audio no-silencio #{logged_audio} ({len(chunk)} bytes) al celular")
                    await ws.send_bytes(chunk)
            finally:
                await stream.aclose()

        async def _forward_ws_to_mic():
            async for msg in ws:
                if msg.type == web.WSMsgType.BINARY:
                    if msg.data:
                        await asyncio.to_thread(bridge.write_mic_chunk, msg.data)
                elif msg.type == web.WSMsgType.TEXT:
                    try:
                        payload = json.loads(msg.data)
                    except Exception:
                        payload = None
                    if isinstance(payload, dict) and payload.get("type") in ("stop", "hangup"):
                        break
                    if isinstance(payload, dict) and payload.get("type") == "agent_mute":
                        def _toggle_agent_mute():
                            ws_url = _find_antigravity_voice_ws_url(target_chat_id=target_chat_id)
                            eval_in_antigravity("""(() => {
                                const btn = document.querySelector('[data-testid="voice-call-agent-mute"]');
                                if (btn) btn.click();
                            })()""", ws_url=ws_url)
                        await asyncio.to_thread(_toggle_agent_mute)
                elif msg.type in (web.WSMsgType.ERROR, web.WSMsgType.CLOSE):
                    break

        async def _delayed_reroute():
            while bridge.is_active and not ws.closed:
                await asyncio.sleep(2.0)
                if not bridge.is_active or ws.closed:
                    break
                try:
                    res_retry = await asyncio.to_thread(bridge.route_antigravity_audio)
                    if res_retry.get("moved_sink_inputs") or res_retry.get("moved_source_outputs"):
                        print(f"[TARS VoiceCall] Re-enrutamiento dinamico de audio: {res_retry}")
                except RuntimeError:
                    break
                except Exception as exc:
                    print(f"[TARS VoiceCall] Error en re-enrutamiento dinamico: {exc}")

        try:
            setup_info = await asyncio.to_thread(bridge.setup)
            print(f"[TARS VoiceCall] Puente PipeWire listo: {setup_info}")

            start_res = await asyncio.to_thread(antigravity_voice_call_start, target_chat_id)
            voice_started = bool(start_res.get("success") or start_res.get("active"))
            print(f"[TARS VoiceCall] Voice Mode start: {start_res}")
            if not voice_started:
                err_msg = start_res.get("error") or "No se pudo iniciar Voice Mode en Antigravity"
                if not ws.closed:
                    await ws.send_json({"type": "error", "error": err_msg})
                return ws

            route_res = await asyncio.to_thread(bridge.route_antigravity_audio)
            print(f"[TARS VoiceCall] Enrutamiento inicial de audio: {route_res}")
            reroute_task = asyncio.create_task(_delayed_reroute())

            async def _monitor_voice_mode_status():
                nonlocal ended_by_antigravity
                last_status_sig = None
                await asyncio.sleep(2.0)
                while bridge.is_active and not ws.closed:
                    try:
                        st = await asyncio.to_thread(antigravity_voice_call_status, target_chat_id)
                        if isinstance(st, dict) and st.get("ok") and st.get("active") and not ws.closed:
                            sig = (st.get("speaker"), st.get("agent_muted"), st.get("warning"))
                            if sig != last_status_sig:
                                last_status_sig = sig
                                try:
                                    await ws.send_json({
                                        "type": "status",
                                        "speaker": st.get("speaker") or "",
                                        "timer": st.get("timer") or "",
                                        "agent_muted": bool(st.get("agent_muted", False)),
                                        "warning": st.get("warning") or "",
                                    })
                                except Exception:
                                    pass
                        if isinstance(st, dict) and st.get("ok") and not st.get("active"):
                            await asyncio.sleep(0.8)
                            if not bridge.is_active or ws.closed:
                                break
                            confirm = await asyncio.to_thread(antigravity_voice_call_status, target_chat_id)
                            if isinstance(confirm, dict) and confirm.get("ok") and not confirm.get("active"):
                                ended_by_antigravity = True
                                print("[TARS VoiceCall] Voice Mode finalizo en Antigravity; cerrando WebSocket de llamada")
                                if not ws.closed:
                                    try:
                                        await ws.send_json({
                                            "type": "ended",
                                            "reason": "antigravity_ended",
                                            "message": "Llamada finalizada desde Antigravity",
                                        })
                                    except Exception:
                                        pass
                                    try:
                                        await ws.close(code=1000, message=b"Voice Mode ended in Antigravity")
                                    except Exception:
                                        pass
                                break
                    except asyncio.CancelledError:
                        raise
                    except Exception as mon_exc:
                        print(f"[TARS VoiceCall] Error monitoreando estado de Voice Mode: {mon_exc}")
                    await asyncio.sleep(1.25)

            speaker_task = asyncio.create_task(_forward_speaker_to_ws())
            mic_task = asyncio.create_task(_forward_ws_to_mic())
            monitor_task = asyncio.create_task(_monitor_voice_mode_status())

            done, _ = await asyncio.wait(
                [mic_task, speaker_task, monitor_task],
                return_when=asyncio.FIRST_COMPLETED,
            )
            for task in done:
                exc = task.exception()
                if exc is not None and not isinstance(exc, asyncio.CancelledError):
                    print(f"[TARS VoiceCall] Tarea finalizada con error: {exc}")
        except asyncio.CancelledError:
            print("[TARS VoiceCall] Conexion WebSocket cancelada")
            raise
        except Exception as exc:
            print(f"[TARS VoiceCall] Error en sesion de llamada: {exc}")
        finally:
            for task in (reroute_task, speaker_task, mic_task, monitor_task):
                if task is not None and not task.done():
                    task.cancel()
            pending_tasks = [t for t in (reroute_task, speaker_task, mic_task, monitor_task) if t is not None]
            if pending_tasks:
                await asyncio.gather(*pending_tasks, return_exceptions=True)

            if not ws.closed:
                try:
                    await ws.close()
                except Exception:
                    pass

            if voice_started and not ended_by_antigravity:
                try:
                    stop_res = await asyncio.to_thread(antigravity_voice_call_stop, target_chat_id)
                    print(f"[TARS VoiceCall] Voice Mode stop: {stop_res}")
                except Exception as exc:
                    print(f"[TARS VoiceCall] Error deteniendo Voice Mode: {exc}")

            try:
                await asyncio.to_thread(bridge.teardown)
                print("[TARS VoiceCall] Puente PipeWire desmontado limpiamente")
            except Exception as exc:
                print(f"[TARS VoiceCall] Error en bridge.teardown(): {exc}")

            if _active_voice_call_ws is ws:
                _active_voice_call_ws = None

    return ws

_ORIGIN_HOST_CACHE = {"ts": 0.0, "local_ip": "", "ts_ip": ""}


def _get_cached_allowed_hosts():
    now = time.monotonic()
    if now - _ORIGIN_HOST_CACHE["ts"] > 30.0:
        _ORIGIN_HOST_CACHE["local_ip"] = (get_local_ip() or "").lower()
        _ORIGIN_HOST_CACHE["ts_ip"] = (get_tailscale_ip() or "").lower()
        _ORIGIN_HOST_CACHE["ts"] = now
    return _ORIGIN_HOST_CACHE["local_ip"], _ORIGIN_HOST_CACHE["ts_ip"]


def _is_allowed_origin(origin):
    if not origin:
        return False
    try:
        from urllib.parse import urlparse as _up
        p = _up(origin)
        if p.scheme != "https":
            return False
        host = (p.hostname or "").lower()
        local_ip, ts_ip = _get_cached_allowed_hosts()
        if host in ("localhost", "127.0.0.1") or (local_ip and host == local_ip):
            return True
        if ts_ip and host == ts_ip:
            return True
        if host.endswith(".ts.net"):
            return True
    except Exception:
        pass
    return False


def init_app():
    PUBLIC_PATHS = {"/", "/sw.js", "/manifest.json", "/api/health"}

    @web.middleware
    async def security_middleware(request, handler):
        origin = request.headers.get("Origin", "")
        allowed_origin = origin if _is_allowed_origin(origin) else ""

        def _apply_security_headers(response):
            if response.prepared:
                return
            if allowed_origin:
                response.headers["Access-Control-Allow-Origin"] = allowed_origin
                response.headers["Vary"] = "Origin"
                response.headers["Access-Control-Allow-Credentials"] = "true"
                response.headers["Access-Control-Allow-Methods"] = "GET, POST, OPTIONS"
                response.headers["Access-Control-Allow-Headers"] = "Content-Type, Authorization, X-TARS-Token"

            response.headers["X-Content-Type-Options"] = "nosniff"
            response.headers["X-Frame-Options"] = "DENY"
            response.headers["Referrer-Policy"] = "no-referrer"
            response.headers["Strict-Transport-Security"] = "max-age=31536000; includeSubDomains"
            response.headers["Content-Security-Policy"] = (
                "default-src 'self'; "
                "script-src 'self'; "
                "worker-src 'self'; "
                "style-src 'self' 'unsafe-inline'; "
                "img-src 'self' data: blob:; "
                "media-src 'self' blob:; "
                "connect-src 'self' wss: https:; "
                "frame-ancestors 'none'; "
                "base-uri 'self'"
            )

            if request.path.startswith("/static/") or request.path in ("/", "/sw.js", "/manifest.json"):
                response.headers["Cache-Control"] = "no-cache, must-revalidate"
                response.headers["Pragma"] = "no-cache"

        if request.method == "OPTIONS":
            resp = web.Response(status=204)
        else:
            is_public = request.path in PUBLIC_PATHS or request.path.startswith("/static/")
            if not is_public and not is_request_authenticated(request):
                resp = web.json_response({"error": "No autorizado: incluya Authorization: Bearer <TARS_AUTH_TOKEN>"}, status=401)
            else:
                try:
                    resp = await handler(request)
                except web.HTTPException as http_ex:
                    _apply_security_headers(http_ex)
                    raise
                if not resp.prepared:
                    q_tok = request.query.get("token", "").strip()
                    if request.path == "/" and q_tok and hmac.compare_digest(q_tok, get_auth_token()):
                        resp.set_cookie(
                            "tars_token",
                            q_tok,
                            httponly=True,
                            secure=True,
                            samesite="Strict",
                            max_age=30 * 24 * 3600,
                            path="/"
                        )

        _apply_security_headers(resp)
        return resp

    async def handle_health(request):
        return web.json_response({"status": "ok"})

    app = web.Application(middlewares=[security_middleware], client_max_size=MAX_UPLOAD_BYTES + 5 * 1024 * 1024)
    app.router.add_get("/api/health", handle_health)
    app.router.add_get("/", handle_index)
    app.router.add_get("/sw.js", handle_sw)
    app.router.add_get("/manifest.json", handle_manifest)
    app.router.add_get("/api/tunnel_url", handle_tunnel_url)
    app.router.add_get("/api/vapid_public_key", handle_vapid_public_key)
    app.router.add_post("/api/push_subscribe", handle_push_subscribe)
    app.router.add_post("/api/push_unsubscribe", handle_push_unsubscribe)
    app.router.add_get("/api/pcs", handle_get_pcs)
    app.router.add_post("/api/select_pc", handle_select_pc)
    app.router.add_post("/api/add_pc", handle_add_pc)
    app.router.add_get("/api/chats", handle_get_chats)
    app.router.add_get("/api/chat_history", handle_chat_history)
    app.router.add_post("/api/switch_chat", handle_switch_chat)
    app.router.add_post("/api/antigravity/new_chat", handle_antigravity_new_chat)
    app.router.add_get("/api/models", handle_get_models)
    app.router.add_post("/api/switch_model", handle_switch_model)
    app.router.add_get("/api/antigravity/permissions", handle_get_antigravity_permissions)
    app.router.add_post("/api/antigravity/permissions", handle_set_antigravity_permissions)
    app.router.add_get("/api/antigravity/interactive", handle_get_antigravity_interactive)
    app.router.add_post("/api/antigravity/interactive/reply", handle_reply_antigravity_interactive)
    app.router.add_post("/api/antigravity/slash", handle_antigravity_slash)
    app.router.add_get("/api/freefall/status", handle_get_freefall_status)
    app.router.add_post("/api/freefall/mode", handle_set_freefall_mode)
    app.router.add_get("/api/cerebro", handle_get_cerebro)
    app.router.add_post("/api/cerebro", handle_set_cerebro)
    app.router.add_get("/api/opencode/permissions", handle_opencode_permissions)
    app.router.add_post("/api/opencode/permission/reply", handle_opencode_permission_reply)
    app.router.add_post("/api/toggle_pc_sound", handle_toggle_pc_sound)
    app.router.add_get("/api/pc_sound", handle_get_pc_sound)
    app.router.add_get("/api/mode", handle_get_mode)
    app.router.add_post("/api/mode", handle_set_mode)
    app.router.add_post("/api/toggle_mobile_voice", handle_toggle_mobile_voice)
    app.router.add_get("/api/connection_mode", handle_get_connection_mode)
    app.router.add_post("/api/connection_mode", handle_set_connection_mode)
    app.router.add_post("/api/test_notify", handle_test_notify)
    app.router.add_post("/api/cancel", handle_cancel)
    app.router.add_post("/api/chat", handle_chat)
    app.router.add_post("/api/audio", handle_audio)
    app.router.add_get("/api/sync", handle_sync)
    app.router.add_get("/api/tts", handle_tts)
    app.router.add_get("/api/download", handle_download)
    app.router.add_get("/api/download_app", handle_download_app)
    app.router.add_get("/api/integraciones/estado", handle_integraciones_estado)
    app.router.add_post("/api/integraciones/luces", handle_integraciones_luces)
    app.router.add_get("/api/integraciones/heladera", handle_integraciones_heladera)
    app.router.add_post("/api/integraciones/heladera", handle_integraciones_heladera)
    app.router.add_get("/api/voice_call/status", handle_voice_call_status)
    app.router.add_post("/api/voice_call/start", handle_voice_call_start)
    app.router.add_post("/api/voice_call/stop", handle_voice_call_stop)
    app.router.add_get("/ws/voice_call", handle_ws_voice_call)
    app.router.add_static("/static/", STATIC_DIR)
    app.router.add_static("/media/", MEDIA_DIR)
    return app


_NET_INFO_LOCK = threading.Lock()
_NET_INFO_CACHE = {
    "local_ip": (0.0, None),
    "ts_ip": (0.0, None),
    "ts_dns": (0.0, None),
}
_NET_INFO_TTL = 30.0


def get_local_ip():
    now = time.monotonic()
    with _NET_INFO_LOCK:
        ts, val = _NET_INFO_CACHE["local_ip"]
        if val is not None and (now - ts) < _NET_INFO_TTL:
            return val
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.connect(("8.8.8.8", 80))
        ip = s.getsockname()[0]
    except Exception:
        ip = "127.0.0.1"
    finally:
        s.close()
    with _NET_INFO_LOCK:
        _NET_INFO_CACHE["local_ip"] = (time.monotonic(), ip)
    return ip

def get_tailscale_ip():
    now = time.monotonic()
    with _NET_INFO_LOCK:
        ts, val = _NET_INFO_CACHE["ts_ip"]
        if ts > 0.0 and (now - ts) < _NET_INFO_TTL:
            return val
    ip = None
    try:
        res = subprocess.check_output(["tailscale", "ip", "-4"], text=True, timeout=2).strip()
        if res:
            ip = res.split()[0]
    except Exception:
        pass
    with _NET_INFO_LOCK:
        _NET_INFO_CACHE["ts_ip"] = (time.monotonic(), ip)
    return ip

def get_tailscale_magicdns():
    now = time.monotonic()
    with _NET_INFO_LOCK:
        ts, val = _NET_INFO_CACHE["ts_dns"]
        if ts > 0.0 and (now - ts) < _NET_INFO_TTL:
            return val
    dns_val = None
    try:
        out = subprocess.check_output(["tailscale", "status", "--json"], text=True, timeout=2.5)
        data = json.loads(out)
        self_node = data.get("Self", {})
        dns_name = self_node.get("DNSName", "").rstrip(".")
        if dns_name and ".ts.net" in dns_name:
            dns_val = dns_name
    except Exception:
        pass
    with _NET_INFO_LOCK:
        _NET_INFO_CACHE["ts_dns"] = (time.monotonic(), dns_val)
    return dns_val

def print_connection_qr(url, display_url=None):
    safe_label = display_url or url.split("?", 1)[0]
    try:
        import qrcode
        qr = qrcode.QRCode(border=1)
        qr.add_data(url)
        qr.make(fit=True)
        print("\n" + "=" * 52)
        print("   CONECTAR DESDE EL CELULAR (ESCANEA EL CODIGO QR):")
        print("=" * 52)
        qr.print_ascii(invert=True)
        print(f" URL: {safe_label} (token y huella TLS embebidos en el QR)")
        print("=" * 52 + "\n")
    except Exception:
        print(f"[TARS Web] Acceso movil disponible en: {safe_label}")

def ensure_ssl_certificates(local_ip, tailscale_ip=None):
    os.makedirs(CERTS_DIR, exist_ok=True)
    magic_dns = get_tailscale_magicdns()

    # Si hay MagicDNS de Tailscale y no hay certificados, intentar obtener certificado oficial Let's Encrypt
    if magic_dns and not (os.path.exists(CERT_FILE) and os.path.exists(KEY_FILE)):
        try:
            print(f"[TARS Web] Detectado dominio Tailscale: {magic_dns}. Solicitando certificado SSL oficial...")
            cmd = ["tailscale", "cert", "--cert-file", CERT_FILE, "--key-file", KEY_FILE, magic_dns]
            res = subprocess.run(cmd, capture_output=True, text=True, timeout=15)
            if res.returncode == 0 and os.path.exists(CERT_FILE) and os.path.exists(KEY_FILE):
                try:
                    os.chmod(KEY_FILE, 0o600)
                except OSError:
                    pass
                print(f"[TARS Web] Certificado SSL oficial Let's Encrypt generado exitosamente para {magic_dns}")
                return
        except Exception as e:
            print(f"[TARS Web] Nota sobre certificado Tailscale: {e}")

    needs_gen = not (os.path.exists(CERT_FILE) and os.path.exists(KEY_FILE))
    if not needs_gen:
        try:
            out = subprocess.check_output(["openssl", "x509", "-text", "-noout", "-in", CERT_FILE], text=True)
            if "Let's Encrypt" in out or ".ts.net" in out or "Tailscale" in out:
                needs_gen = False
            else:
                if f"IP Address:{local_ip}" not in out and f"IP:{local_ip}" not in out:
                    needs_gen = True
                if tailscale_ip and f"IP Address:{tailscale_ip}" not in out:
                    needs_gen = True
        except Exception:
            needs_gen = True

    if needs_gen:
        host_name = socket.gethostname()
        san_parts = [
            "DNS:pop-os.local",
            f"DNS:{host_name}.local",
            f"DNS:{host_name}",
            "DNS:localhost",
            "IP:127.0.0.1",
            f"IP:{local_ip}"
        ]
        if magic_dns:
            san_parts.append(f"DNS:{magic_dns}")
        if tailscale_ip:
            san_parts.append(f"IP:{tailscale_ip}")
            san_parts.append("DNS:pop-os")

        san = "subjectAltName=" + ",".join(san_parts)
        cmd = [
            "openssl", "req", "-x509", "-newkey", "rsa:2048",
            "-keyout", KEY_FILE, "-out", CERT_FILE,
            "-days", "365", "-nodes",
            "-subj", f"/CN={local_ip}",
            "-addext", san
        ]
        try:
            subprocess.run(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=True)
            try:
                os.chmod(KEY_FILE, 0o600)
            except OSError:
                pass
            print(f"[TARS Web] Certificado SSL generado con exito para IP {local_ip}")
        except Exception as e:
            print(f"[TARS Web] Error generando certificado SSL: {e}")

async def _pipe_stream(reader, writer):
    try:
        while True:
            data = await reader.read(65536)
            if not data:
                break
            writer.write(data)
            await writer.drain()
    except Exception:
        pass
    finally:
        try:
            writer.close()
        except Exception:
            pass

async def _handle_dual_8443(client_reader, client_writer, internal_tls_port, default_host):
    backend_writer = None
    try:
        first_chunk = await asyncio.wait_for(client_reader.read(4096), timeout=5.0)
        if not first_chunk:
            return
        # 0x16 = TLS Handshake (ClientHello)
        if first_chunk[0] == 0x16:
            backend_reader, backend_writer = await asyncio.wait_for(
                asyncio.open_connection("127.0.0.1", internal_tls_port),
                timeout=5.0,
            )
            backend_writer.write(first_chunk)
            await backend_writer.drain()
            await asyncio.gather(
                _pipe_stream(client_reader, backend_writer),
                _pipe_stream(backend_reader, client_writer)
            )
        else:
            # Plain HTTP on 8443 -> Redirect seguro a https:// (sin Open Redirect ni CRLF injection)
            req_text = first_chunk.decode("latin-1", errors="ignore")
            safe_host = f"{default_host}:8443"
            path = "/"
            lines = req_text.splitlines()
            if lines:
                parts = lines[0].split()
                if len(parts) >= 2:
                    raw_path = parts[1]
                    if raw_path.startswith("/") and not raw_path.startswith("//") and "\r" not in raw_path and "\n" not in raw_path:
                        path = raw_path
            location = f"https://{safe_host}{path}"
            resp = (
                f"HTTP/1.1 302 Found\r\n"
                f"Location: {location}\r\n"
                f"Content-Length: 0\r\n"
                f"Connection: close\r\n\r\n"
            )
            client_writer.write(resp.encode("latin-1"))
            await client_writer.drain()
    except Exception:
        pass
    finally:
        for w in (backend_writer, client_writer):
            if w is not None:
                try:
                    w.close()
                except Exception:
                    pass

async def watch_transcript_for_push():
    # Inicializar en el paso actual para no re-notificar mensajes viejos al arrancar
    try:
        if is_remote_pc_active():
            rem_ip = get_active_pc_ip()
            rem_sync = await asyncio.to_thread(remote_api_request, rem_ip, "/api/sync?last_index=999999", "GET", None, 2.5)
            if isinstance(rem_sync, dict):
                LAST_NOTIFIED_STEP["idx"] = int(rem_sync.get("step_index") or 0)
        elif get_cerebro() == "opencode":
            # Marcar lo ya presente como notificado: solo empujamos turnos nuevos
            for listo in await asyncio.to_thread(turnos_listos_para_push):
                PUSH_ENTREGADOS_PUENTE[listo["chat_id"]] = listo["msg_id"]
        else:
            idx, _, _ = await asyncio.to_thread(get_latest_transcript_message)
            LAST_NOTIFIED_STEP["idx"] = idx
    except Exception:
        pass

    while True:
        await asyncio.sleep(1.5)
        try:
            if is_remote_pc_active():
                # Si la PC remota está configurada, comprobar que siga online
                rem_ip = get_active_pc_ip()
                is_alive = await asyncio.to_thread(check_tcp_port, rem_ip, 8443, 0.45)
                if not is_alive:
                    mark_remote_pc_unreachable(rem_ip)
                else:
                    # La PC remota maneja sus propios push notifications directamente
                    await asyncio.sleep(2.0)
                    continue
            elif get_cerebro() == "opencode":
                # Turnos de OpenCode: push al entrar en idle con respuesta sin avisar
                listos = await asyncio.to_thread(turnos_listos_para_push)
                for listo in listos:
                    PUSH_ENTREGADOS_PUENTE[listo["chat_id"]] = listo["msg_id"]
                    await asyncio.to_thread(
                        send_web_push_all,
                        "TARS - OpenCode",
                        listo["contenido"],
                        "/",
                        "tars-latest-notification"
                    )
                # Permisos pendientes: push una vez por pedido
                permisos = await asyncio.to_thread(permisos_para_push)
                for ficha in permisos:
                    PUSH_PERMISOS_ENVIADOS[ficha["chat_id"]] = ficha["request_id"]
                    detalle = ", ".join(str(r) for r in (ficha.get("resources") or [])[:3])
                    cuerpo = f"TARS pide permiso {ficha.get('action') or ''}: {detalle}" if detalle else "TARS esta esperando tu permiso para seguir."
                    await asyncio.to_thread(
                        send_web_push_all,
                        "TARS - Permiso pendiente",
                        cuerpo,
                        "/",
                        "tars-permission-notification"
                    )
            else:
                latest_idx, latest_msg, proc_info = await asyncio.to_thread(get_latest_transcript_message)
                if not proc_info.get("is_processing") and latest_idx > LAST_NOTIFIED_STEP["idx"] and latest_msg:
                    LAST_NOTIFIED_STEP["idx"] = latest_idx
                    await asyncio.to_thread(
                        send_web_push_all,
                        "TARS - Antigravity",
                        latest_msg,
                        "/",
                        "tars-latest-notification"
                    )
        except Exception as e:
            print(f"[TARS Web] Error en watch_transcript_for_push: {e}")

async def async_main():
    port = 8443
    internal_tls_port = 8444
    http_port = 8080
    app = init_app()

    local_ip = get_local_ip()
    ts_ip = get_tailscale_ip()
    ensure_ssl_certificates(local_ip, ts_ip)

    # Iniciar monitor autonomo de respuestas para enviar Push aunque el navegador del celular este cerrado
    watcher_task = asyncio.create_task(watch_transcript_for_push())

    # Publicar alias pop-os.local por mDNS en la red local
    avahi_proc = None
    try:
        avahi_proc = subprocess.Popen(
            ["avahi-publish", "-a", "-R", "pop-os.local", local_ip],
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL
        )
    except Exception:
        avahi_proc = None

    runner = web.AppRunner(app)
    await runner.setup()

    server_8443 = None
    try:
        ssl_context = None
        if os.path.exists(CERT_FILE) and os.path.exists(KEY_FILE):
            try:
                os.chmod(KEY_FILE, 0o600)
            except OSError:
                pass
            ssl_context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
            ssl_context.minimum_version = ssl.TLSVersion.TLSv1_2
            ssl_context.load_cert_chain(CERT_FILE, KEY_FILE)

        if ssl_context:
            tls_site = web.TCPSite(runner, "127.0.0.1", internal_tls_port, ssl_context=ssl_context)
            await tls_site.start()
            default_host = ts_ip or local_ip
            server_8443 = await asyncio.start_server(
                lambda r, w: _handle_dual_8443(r, w, internal_tls_port, default_host),
                host=["0.0.0.0", "::"],
                port=port
            )
            # Puerto HTTP plano 8080 deshabilitado por seguridad (F-01); solo HTTPS en 8443.
            magic_dns = get_tailscale_magicdns()
            primary_url = None
            if magic_dns:
                primary_url = f"https://{magic_dns}:{port}"
            elif ts_ip:
                primary_url = f"https://{ts_ip}:{port}"
            else:
                primary_url = f"https://{local_ip}:{port}"

            host_label = socket.gethostname().lower()
            print(f"[TARS Web] HTTPS + Auto-Redirect HTTP->HTTPS habilitado en puerto {port}:")
            if magic_dns:
                print(f"           - https://{magic_dns}:{port} (SSL Oficial Let's Encrypt - PWA)")
            print(f"           - https://{local_ip}:{port}")
            print(f"           - https://{host_label}.local:{port}")
            if ts_ip:
                print(f"           - https://{ts_ip}:{port} (Remoto Tailscale)")

            auth_token = get_auth_token()
            cert_fp = get_cert_sha256_fingerprint()
            print(f"[TARS Web] Autenticacion Bearer habilitada (archivo: {AUTH_TOKEN_FILE}, permisos 0600).")
            if primary_url:
                q = _build_qr_query(auth_token, cert_fp)
                print_connection_qr(f"{primary_url}{q}", display_url=primary_url)

            await server_8443.serve_forever()
        else:
            if os.environ.get("TARS_ALLOW_INSECURE_HTTP") != "1":
                raise RuntimeError("Certificados TLS ausentes: negandose a iniciar sin HTTPS. Defina TARS_ALLOW_INSECURE_HTTP=1 solo para depuracion local en 127.0.0.1.")
            site = web.TCPSite(runner, "127.0.0.1", port)
            await site.start()
            print(f"[TARS Web] Servidor de depuracion (sin SSL, solo localhost) en: http://127.0.0.1:{port}")
            while True:
                await asyncio.sleep(3600)
    finally:
        watcher_task.cancel()
        if server_8443 is not None:
            server_8443.close()
            try:
                await server_8443.wait_closed()
            except Exception:
                pass
        if avahi_proc is not None and avahi_proc.poll() is None:
            try:
                avahi_proc.terminate()
                avahi_proc.wait(timeout=2)
            except Exception:
                try:
                    avahi_proc.kill()
                except Exception:
                    pass
        await runner.cleanup()

def main():
    asyncio.run(async_main())

if __name__ == "__main__":
    main()
