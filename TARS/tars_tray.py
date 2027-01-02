#!/usr/bin/env python3
import sys
import os
import json
import time
import threading
import subprocess
from PyQt5.QtWidgets import (
    QApplication,
    QSystemTrayIcon,
    QMenu,
    QAction,
    QActionGroup,
    QWidget,
    QWidgetAction,
    QHBoxLayout,
    QLabel,
    QSlider,
)
from PyQt5.QtGui import QIcon, QCursor
from PyQt5.QtCore import QTimer, Qt

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
if BASE_DIR not in sys.path:
    sys.path.insert(0, BASE_DIR)

try:
    from tars_rutas import (
        cargar_estado,
        etiqueta_servicio_opencode,
        guardar_llave_estado,
        recurso_tars,
        ruta_estado,
        servicio_opencode,
    )
except ImportError as exc:
    # Respaldo minimo si el instalador no llevo tars_rutas.py
    print(f"[TARS] No pude importar tars_rutas ({exc}); uso rutas basicas.", file=sys.stderr)

    def directorio_config_tars():
        return os.environ.get("TARS_CONFIG_DIR") or os.path.expanduser("~/.gemini/config")

    def ruta_estado():
        return os.path.join(directorio_config_tars(), "tars_state.json")

    def cargar_estado():
        try:
            with open(ruta_estado(), "r", encoding="utf-8") as archivo:
                datos = json.load(archivo)
            return datos if isinstance(datos, dict) else {}
        except Exception:
            return {}

    def guardar_llave_estado(clave, valor):
        tmp_path = None
        try:
            datos = cargar_estado()
            datos[clave] = valor
            ruta = ruta_estado()
            os.makedirs(os.path.dirname(ruta), exist_ok=True)
            tmp_path = f"{ruta}.{os.getpid()}.tmp"
            fd = os.open(tmp_path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
            try:
                with os.fdopen(fd, "w", encoding="utf-8") as archivo:
                    json.dump(datos, archivo)
            except Exception:
                try:
                    os.close(fd)
                except OSError:
                    pass
                raise
            try:
                os.chmod(tmp_path, 0o600)
            except OSError:
                pass
            os.replace(tmp_path, ruta)
            return True
        except Exception:
            if tmp_path and os.path.exists(tmp_path):
                try:
                    os.remove(tmp_path)
                except OSError:
                    pass
            return False

    def recurso_tars(nombre, extra=()):
        for ruta in (os.path.join(BASE_DIR, nombre), os.path.join(directorio_config_tars(), nombre)):
            if os.path.exists(ruta):
                return ruta
        return os.path.join(BASE_DIR, nombre)

    def servicio_opencode():
        return {"disponible": False, "corriendo": False, "url": "", "puerto": None, "pid": None}

    def etiqueta_servicio_opencode(info):
        return "OpenCode apagado"

STATE_FILE = ruta_estado()
FREEFALL_CONSENT_FILE = os.path.join(os.path.dirname(STATE_FILE), "freefall_drive_consent.json")
ICON_GREEN = recurso_tars("tars_green.png")
ICON_YELLOW = recurso_tars("tars_yellow.png")
ICON_RED = recurso_tars("tars_red.png")

START_CHIME = recurso_tars("tars_record_start.wav")
END_CHIME = recurso_tars("tars_record_end.wav")
CANCEL_TONE = recurso_tars("tars_cancel_tone.wav")

ICON_CEREBRO = {
    "opencode": recurso_tars("tars_cerebro_opencode.png"),
    "antigravity": recurso_tars("tars_cerebro_antigravity.png"),
}
try:
    # Si faltan los PNG del selector de cerebro se generan una vez y listo
    from tars_iconos_cerebro import asegurar_iconos as _asegurar_iconos
    ICON_CEREBRO.update(_asegurar_iconos())
except Exception:
    pass
NOMBRE_CEREBRO = {"opencode": "OpenCode", "antigravity": "Antigravity"}
CEREBROS = ("opencode", "antigravity")

# Cada cuantos ticks del timer (500 ms) se vuelve a consultar el servicio
INTERVALO_ESTADO_SERVICIO = 6


def _notify_async(title, msg, timeout_ms=2000):
    def _worker():
        try:
            subprocess.run(
                ["notify-send", title, msg, "-t", str(int(timeout_ms))],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                check=False,
                timeout=3,
            )
        except Exception:
            pass
    threading.Thread(target=_worker, name="tars-notify", daemon=True).start()


def _play_sound_async(path):
    if not path or not os.path.exists(path):
        return
    def _worker():
        try:
            subprocess.run(
                ["paplay", path],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                check=False,
                timeout=10,
            )
        except Exception:
            pass
    threading.Thread(target=_worker, name="tars-sound", daemon=True).start()


def get_freefall_drive():
    try:
        if not os.path.exists(FREEFALL_CONSENT_FILE):
            return False
        with open(FREEFALL_CONSENT_FILE, "r", encoding="utf-8") as f:
            data = json.load(f)
        return isinstance(data, dict) and data.get("drive_enabled") is True
    except Exception:
        return False


def save_freefall_drive(enabled):
    tmp_path = None
    try:
        os.makedirs(os.path.dirname(FREEFALL_CONSENT_FILE), exist_ok=True)
        payload = {
            "drive_enabled": bool(enabled),
            "source": "tars_tray",
            "updated_at": time.time(),
        }
        tmp_path = f"{FREEFALL_CONSENT_FILE}.{os.getpid()}.tmp"
        fd = os.open(tmp_path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                json.dump(payload, f, indent=2)
                f.write("\n")
        except Exception:
            try:
                os.close(fd)
            except OSError:
                pass
            raise
        try:
            os.chmod(tmp_path, 0o600)
        except OSError:
            pass
        os.replace(tmp_path, FREEFALL_CONSENT_FILE)
        msg = (
            "Control de pantalla ACTIVO (doble Esc para detener)"
            if enabled
            else "Control de pantalla en modo seguro (Dry-Run)"
        )
        _notify_async("TARS FreeFall", msg, 2500)
    except Exception:
        if tmp_path and os.path.exists(tmp_path):
            try:
                os.remove(tmp_path)
            except OSError:
                pass


def get_pc_voice_muted():
    try:
        data = cargar_estado()
        return bool(data.get("pc_audio_muted", False))
    except Exception:
        return False


def save_pc_voice_muted(muted):
    try:
        muted = bool(muted)
        guardar_llave_estado("pc_audio_muted", muted)
        if muted:
            stop_all_speech()
        msg = "Voz en PC silenciada" if muted else "Voz en PC activada"
        _notify_async("TARS", msg, 2000)
    except Exception:
        pass


def get_pc_voice_volume():
    try:
        vol = int(cargar_estado().get("pc_voice_volume", 100))
        return max(0, min(100, vol))
    except Exception:
        return 100


def save_pc_voice_volume(volume, notify=True):
    try:
        vol = max(0, min(100, int(volume)))
        guardar_llave_estado("pc_voice_volume", vol)
        if vol == 0:
            guardar_llave_estado("pc_audio_muted", True)
            stop_all_speech()
        elif get_pc_voice_muted():
            guardar_llave_estado("pc_audio_muted", False)
        if notify:
            _notify_async("TARS", f"Volumen de voz en PC: {vol}%", 1800)
    except Exception:
        pass


def get_voice():
    try:
        return cargar_estado().get("voice", "edge")
    except Exception:
        return "edge"

def save_voice(voice):
    try:
        guardar_llave_estado("voice", voice)
        msg = "Voz Clásica (Tomás)" if voice == "edge" else "Voz Neuronal (Puck)"
        _notify_async("TARS", f"Voz seleccionada: {msg}", 2000)
    except Exception:
        pass

def get_brain():
    """Cerebro activo. Por defecto OpenCode, como quedo cerrado con el usuario."""
    try:
        valor = cargar_estado().get("cerebro", "opencode")
        return valor if valor in CEREBROS else "opencode"
    except Exception:
        return "opencode"

def save_brain(brain):
    """
    Escribe la llave cerebro en tars_state.json sin reiniciar nada: el server,
    el wake word y el tray lo releen en cada vuelta.
    """
    if not guardar_llave_estado("cerebro", brain):
        return False
    nombre = NOMBRE_CEREBRO.get(brain, brain)
    _notify_async("TARS", f"Cerebro seleccionado: {nombre}", 2000)
    return True

def get_mode():
    try:
        return cargar_estado().get("mode", "auto")
    except Exception:
        return "auto"

def stop_all_speech():
    for pat in ("paplay.*antigravity_response", "paplay.*wa_msg", "ffplay.*antigravity_response", "tars_player.py"):
        try:
            subprocess.run(["pkill", "-9", "-f", pat], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=2)
        except Exception:
            pass
    try:
        from tars_rutas import ruta_runtime
        for lk in (ruta_runtime("tars_speaking.lock"), ruta_runtime("tars_dictating.lock")):
            if os.path.exists(lk):
                os.remove(lk)
    except Exception:
        pass

def save_mode(mode):
    try:
        guardar_llave_estado("mode", mode)
    except Exception:
        pass
        
    sound = None
    msg = ""
    if mode == "auto":
        sound = START_CHIME
        msg = "Modo: Verde - Escucha Automatica"
    elif mode == "button":
        sound = END_CHIME
        msg = "Modo: Amarillo - Solo Boton F12"
    elif mode == "off":
        # Cortar inmediatamente cualquier reproducción de voz activa de TARS
        stop_all_speech()
        sound = CANCEL_TONE
        msg = "Modo: Rojo - Silencio Total"

    _notify_async("TARS", msg, 2000)
    _play_sound_async(sound)

class TarsTrayApp:
    def __init__(self):
        self.app = QApplication(sys.argv)
        self.app.setQuitOnLastWindowClosed(False)

        self.tray = QSystemTrayIcon()
        self.current_mode = get_mode()
        self.current_voice = get_voice()
        self.current_brain = get_brain()
        self.current_freefall_drive = get_freefall_drive()
        self.current_voice_muted = get_pc_voice_muted()
        self.current_voice_volume = get_pc_voice_volume()

        # Estado del servicio OpenCode: se consulta en un hilo para no
        # trabar la interfaz con el chequeo de puerto.
        self._tick_estado = 0
        self._hilo_estado = None
        self._estado_servicio = servicio_opencode()
        self._texto_servicio = ""

        self.create_menu()
        self.update_display(self.current_mode)
        self.update_brain_display(self.current_brain)
        self.update_service_display()

        self.tray.activated.connect(self.on_tray_activated)
        self.tray.show()

        # Timer para sincronizar si el estado cambia por voz o F12
        self.timer = QTimer()
        self.timer.timeout.connect(self.check_state_sync)
        self.timer.start(500)

    def on_tray_activated(self, reason):
        # Desplegar el menú selector directamente en la posición del cursor
        self.menu.popup(QCursor.pos())

    def create_menu(self):
        self.menu = QMenu()

        self.header_action = QAction("Estado: " + self.current_mode.upper(), self.menu)
        self.header_action.setEnabled(False)
        self.menu.addAction(self.header_action)

        self.service_action = QAction("OpenCode: verificando", self.menu)
        self.service_action.setEnabled(False)
        self.menu.addAction(self.service_action)
        self.menu.addSeparator()

        self.group = QActionGroup(self.menu)

        self.action_auto = QAction("Modo Verde: Automático (Hola TARS)", self.menu, checkable=True)
        self.action_auto.triggered.connect(lambda: self.switch_mode("auto"))
        self.group.addAction(self.action_auto)
        self.menu.addAction(self.action_auto)

        self.action_button = QAction("Modo Amarillo: Solo Botón (F12)", self.menu, checkable=True)
        self.action_button.triggered.connect(lambda: self.switch_mode("button"))
        self.group.addAction(self.action_button)
        self.menu.addAction(self.action_button)

        self.action_off = QAction("Modo Rojo: Apagar TARS (Silencio)", self.menu, checkable=True)
        self.action_off.triggered.connect(lambda: self.switch_mode("off"))
        self.group.addAction(self.action_off)
        self.menu.addAction(self.action_off)

        self.menu.addSeparator()

        # Submenú de Selección de Voz
        self.voice_menu = self.menu.addMenu("Voz de TARS")
        self.voice_group = QActionGroup(self.voice_menu)

        self.action_voice_edge = QAction("Clásica (Tomás / Edge)", self.voice_menu, checkable=True)
        self.action_voice_edge.triggered.connect(lambda: self.switch_voice("edge"))
        self.voice_group.addAction(self.action_voice_edge)
        self.voice_menu.addAction(self.action_voice_edge)

        self.action_voice_puck = QAction("Neuronal (Puck / Gemini)", self.voice_menu, checkable=True)
        self.action_voice_puck.triggered.connect(lambda: self.switch_voice("puck"))
        self.voice_group.addAction(self.action_voice_puck)
        self.voice_menu.addAction(self.action_voice_puck)

        self.update_voice_display(self.current_voice)

        # Control directo de Silencio y Barra de Volumen (0-100%) de Voz en PC
        self.action_voice_mute = QAction("Voz en PC: Activada", self.menu, checkable=True)
        self.action_voice_mute.triggered.connect(self.toggle_pc_voice_mute)
        self.menu.addAction(self.action_voice_mute)

        vol_widget = QWidget(self.menu)
        vol_layout = QHBoxLayout(vol_widget)
        vol_layout.setContentsMargins(14, 4, 14, 6)
        vol_layout.setSpacing(8)
        self.volume_label = QLabel(f"{self.current_voice_volume}%", vol_widget)
        self.volume_label.setMinimumWidth(36)
        self.volume_slider = QSlider(Qt.Horizontal, vol_widget)
        self.volume_slider.setRange(0, 100)
        self.volume_slider.setSingleStep(5)
        self.volume_slider.setPageStep(10)
        self.volume_slider.setMinimumWidth(140)
        self.volume_slider.setValue(0 if self.current_voice_muted else self.current_voice_volume)
        self.volume_slider.valueChanged.connect(self.on_volume_slider_changed)
        self.volume_slider.sliderReleased.connect(self.on_volume_slider_released)
        vol_layout.addWidget(QLabel("Vol:", vol_widget))
        vol_layout.addWidget(self.volume_slider)
        vol_layout.addWidget(self.volume_label)

        self.volume_widget_action = QWidgetAction(self.menu)
        self.volume_widget_action.setDefaultWidget(vol_widget)
        self.menu.addAction(self.volume_widget_action)

        self.update_pc_voice_audio_display(self.current_voice_muted, self.current_voice_volume)

        self.menu.addSeparator()

        # Acceso directo para vincular celular por QR
        self.action_qr = QAction("Conectar Celular (Código QR)", self.menu)
        self.action_qr.triggered.connect(self.show_qr_dialog)
        self.menu.addAction(self.action_qr)

        # Control de Pantalla FreeFall (Drive / Dry-Run)
        self.action_freefall_drive = QAction("Control de Pantalla (FreeFall: Dry-Run)", self.menu, checkable=True)
        self.action_freefall_drive.triggered.connect(self.toggle_freefall_drive)
        self.menu.addAction(self.action_freefall_drive)
        self.update_freefall_display(self.current_freefall_drive)

        self.menu.addSeparator()

        # Submenú de Selección de Cerebro
        self.brain_menu = self.menu.addMenu("Cerebro de TARS")
        self.brain_group = QActionGroup(self.brain_menu)

        self.action_brain_opencode = QAction("OpenCode", self.brain_menu, checkable=True)
        self.action_brain_opencode.triggered.connect(lambda: self.switch_brain("opencode"))
        self.brain_group.addAction(self.action_brain_opencode)
        self.brain_menu.addAction(self.action_brain_opencode)

        self.action_brain_antigravity = QAction("Antigravity", self.brain_menu, checkable=True)
        self.action_brain_antigravity.triggered.connect(lambda: self.switch_brain("antigravity"))
        self.brain_group.addAction(self.action_brain_antigravity)
        self.brain_menu.addAction(self.action_brain_antigravity)

        self.menu.addSeparator()
        self.action_exit = QAction("Salir", self.menu)
        self.action_exit.triggered.connect(self.exit_app)
        self.menu.addAction(self.action_exit)

        self.tray.setContextMenu(self.menu)

    def show_qr_dialog(self):
        try:
            from tars_qr_dialog import TarsQRDialog
            dialog = TarsQRDialog()
            dialog.exec_()
        except Exception as e:
            print(f"[TARS Tray] Error mostrando diálogo QR: {e}")

    def exit_app(self):
        try:
            self.tray.hide()
        except Exception:
            pass
        save_mode("off")
        stop_all_speech()
        try:
            subprocess.run(
                ["systemctl", "--user", "stop", "--no-block", "tars-wake-word.service", "antigravity-f12.service", "tars-tray.service"],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                timeout=5,
            )
        except Exception:
            pass
        self.app.quit()

    def toggle_freefall_drive(self, checked):
        enabled = bool(checked)
        self.current_freefall_drive = enabled
        save_freefall_drive(enabled)
        self.update_freefall_display(enabled)
        self.update_display(self.current_mode)

    def update_freefall_display(self, enabled):
        enabled = bool(enabled)
        self.action_freefall_drive.blockSignals(True)
        self.action_freefall_drive.setChecked(enabled)
        self.action_freefall_drive.setText(
            "Control de Pantalla (FreeFall: Drive ON)"
            if enabled
            else "Control de Pantalla (FreeFall: Dry-Run)"
        )
        self.action_freefall_drive.blockSignals(False)

    def toggle_pc_voice_mute(self, checked):
        muted = bool(checked)
        self.current_voice_muted = muted
        save_pc_voice_muted(muted)
        self.update_pc_voice_audio_display(muted, self.current_voice_volume)
        self.update_display(self.current_mode)

    def switch_pc_voice_volume(self, vol_pct):
        vol_pct = max(0, min(100, int(vol_pct)))
        self.current_voice_volume = vol_pct
        self.current_voice_muted = (vol_pct == 0)
        save_pc_voice_volume(vol_pct)
        self.update_pc_voice_audio_display(self.current_voice_muted, vol_pct)
        self.update_display(self.current_mode)

    def on_volume_slider_changed(self, value):
        vol_pct = max(0, min(100, int(value)))
        self.current_voice_volume = vol_pct
        self.current_voice_muted = (vol_pct == 0)
        save_pc_voice_volume(vol_pct, notify=False)
        self.update_pc_voice_audio_display(self.current_voice_muted, vol_pct, update_slider=False)
        self.update_display(self.current_mode)

    def on_volume_slider_released(self):
        vol_pct = int(self.volume_slider.value())
        save_pc_voice_volume(vol_pct, notify=True)

    def update_pc_voice_audio_display(self, muted, volume, update_slider=True):
        muted = bool(muted)
        volume = max(0, min(100, int(volume)))
        self.action_voice_mute.blockSignals(True)
        self.action_voice_mute.setChecked(muted)
        self.action_voice_mute.setText(
            "Voz en PC: Silenciada (clic para activar)"
            if muted
            else f"Voz en PC: {volume}% (clic para silenciar)"
        )
        self.action_voice_mute.blockSignals(False)
        display_vol = 0 if muted else volume
        self.volume_label.setText(f"{display_vol}%")
        if update_slider and hasattr(self, "volume_slider") and not self.volume_slider.isSliderDown():
            self.volume_slider.blockSignals(True)
            self.volume_slider.setValue(display_vol)
            self.volume_slider.blockSignals(False)

    def switch_voice(self, new_voice):
        if self.current_voice != new_voice:
            self.current_voice = new_voice
            save_voice(new_voice)
            self.update_voice_display(new_voice)

    def update_voice_display(self, voice):
        if voice == "puck":
            self.action_voice_puck.setChecked(True)
        else:
            self.action_voice_edge.setChecked(True)

    def switch_brain(self, new_brain):
        if new_brain not in CEREBROS:
            return
        if self.current_brain != new_brain:
            self.current_brain = new_brain
            save_brain(new_brain)
            self.update_brain_display(new_brain)

    def update_brain_display(self, brain):
        acciones = {
            "opencode": self.action_brain_opencode,
            "antigravity": self.action_brain_antigravity,
        }
        for nombre, accion in acciones.items():
            if brain == nombre:
                accion.setChecked(True)
            icono = ICON_CEREBRO.get(nombre)
            if icono and os.path.exists(icono):
                accion.setIcon(QIcon(icono))

    def update_service_display(self):
        texto = etiqueta_servicio_opencode(self._estado_servicio)
        if texto != self._texto_servicio:
            self._texto_servicio = texto
            self.service_action.setText(texto)

    def _consultar_servicio(self):
        """Dispara la consulta del servicio en un hilo corto, sin bloquear Qt."""
        if self._hilo_estado is not None and self._hilo_estado.is_alive():
            return

        def _trabajo():
            try:
                self._estado_servicio = servicio_opencode()
            except Exception:
                self._estado_servicio = {"corriendo": False, "puerto": None}

        self._hilo_estado = threading.Thread(target=_trabajo, name="estado-opencode", daemon=True)
        self._hilo_estado.start()

    def switch_mode(self, new_mode):
        if self.current_mode != new_mode:
            self.current_mode = new_mode
            save_mode(new_mode)
            self.update_display(new_mode)

    def update_display(self, mode):
        self.header_action.setText(f"Estado: {mode.upper()}")
        if mode == "auto":
            icon_path = ICON_GREEN
            tooltip = "TARS: Escucha Automática (Hola TARS)"
            self.action_auto.setChecked(True)
        elif mode == "button":
            icon_path = ICON_YELLOW
            tooltip = "TARS: Modo Solo Tecla (F12)"
            self.action_button.setChecked(True)
        else:
            icon_path = ICON_RED
            tooltip = "TARS: Apagado (Micrófono cerrado)"
            self.action_off.setChecked(True)

        if self.current_voice_muted or self.current_voice_volume == 0:
            tooltip += " | Voz PC Silenciada"
        elif self.current_voice_volume < 100:
            tooltip += f" | Voz PC {self.current_voice_volume}%"
        if self.current_freefall_drive:
            tooltip += " | FreeFall Drive ON"
        if os.path.exists(icon_path):
            self.tray.setIcon(QIcon(icon_path))
        self.tray.setToolTip(tooltip)

    def check_state_sync(self):
        state = cargar_estado()
        disk_mode = state.get("mode", "auto")
        if disk_mode != self.current_mode:
            self.current_mode = disk_mode
            self.update_display(disk_mode)

        disk_ff = get_freefall_drive()
        if disk_ff != self.current_freefall_drive:
            self.current_freefall_drive = disk_ff
            self.update_freefall_display(disk_ff)
            self.update_display(self.current_mode)

        disk_voice = state.get("voice", "edge")
        if disk_voice != self.current_voice:
            self.current_voice = disk_voice
            self.update_voice_display(disk_voice)

        disk_muted = bool(state.get("pc_audio_muted", False))
        try:
            disk_vol = max(0, min(100, int(state.get("pc_voice_volume", 100))))
        except Exception:
            disk_vol = 100
        if disk_muted != self.current_voice_muted or disk_vol != self.current_voice_volume:
            self.current_voice_muted = disk_muted
            self.current_voice_volume = disk_vol
            self.update_pc_voice_audio_display(disk_muted, disk_vol)
            self.update_display(self.current_mode)

        raw_brain = state.get("cerebro", "opencode")
        disk_brain = raw_brain if raw_brain in CEREBROS else "opencode"
        if disk_brain != self.current_brain:
            self.current_brain = disk_brain
            self.update_brain_display(disk_brain)

        self._tick_estado += 1
        if self._tick_estado % INTERVALO_ESTADO_SERVICIO == 1:
            self._consultar_servicio()
        self.update_service_display()

    def run(self):
        sys.exit(self.app.exec_())

if __name__ == "__main__":
    app = TarsTrayApp()
    app.run()
