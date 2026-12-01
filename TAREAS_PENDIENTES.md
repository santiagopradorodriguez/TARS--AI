# Tareas Pendientes y Mejoras - TARS

Todas las tareas pendientes fueron implementadas y verificadas (ver `FIX_CHANGELOG.md`, seccion 6):

1. [Completado] **Cuelgue automatico del Modo Llamada desde Antigravity:** Monitor de estado en `handle_ws_voice_call` (`TARS/tars_web_server.py`) y cierre inmediato en `TARS/web/static/app.js`.
2. [Completado] **Ordenamiento de chats por Pineados y Ultimo Uso:** Deteccion de pineados via CDP/disco/cache, inclusion garantizada y ordenamiento por `pinned` + ultima modificacion/ultimo uso en `/api/chats`.
3. [Completado] **Acceso seguro a multimedia generada en Antigravity desde el celular:** Allowlist verificada de videos, imagenes y audios referenciados en conversaciones activas de Antigravity en `/api/download` con proteccion contra path traversal, soporte `?inline=1` y reproductor inline en el cliente movil.
