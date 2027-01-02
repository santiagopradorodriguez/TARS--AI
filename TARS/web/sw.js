const CACHE_NAME = 'tars-shell-v9.4';
const PRECACHE_ASSETS = [
    '/',
    '/static/style.css?v=9.4',
    '/static/app.js?v=9.4',
    '/static/voice_call_worklet.js?v=9.4',
    '/manifest.json',
    '/static/icon-192.png'
];

self.addEventListener('install', (event) => {
    event.waitUntil(
        caches.open(CACHE_NAME).then((cache) => {
            return cache.addAll(PRECACHE_ASSETS).catch((e) => {
                console.log('[SW] Precache parcial:', e);
            });
        }).then(() => self.skipWaiting())
    );
});

self.addEventListener('activate', (event) => {
    event.waitUntil(
        caches.keys().then((keys) => {
            return Promise.all(
                keys.filter((k) => k !== CACHE_NAME).map((k) => caches.delete(k))
            );
        }).then(() => self.clients.claim())
    );
});

self.addEventListener('fetch', (event) => {
    const reqUrl = event.request.url || '';
    // No interceptar APIs, WebSockets, media ni URLs con credenciales en query
    if (
        reqUrl.includes('/api/') ||
        reqUrl.includes('/ws') ||
        reqUrl.includes('/media/') ||
        reqUrl.includes('token=') ||
        reqUrl.includes('fp=')
    ) {
        return;
    }
    if (event.request.method === 'GET') {
        event.respondWith(
            fetch(event.request)
                .then((response) => {
                    if (response && response.status === 200 && response.type === 'basic') {
                        const copy = response.clone();
                        caches.open(CACHE_NAME).then((cache) => cache.put(event.request, copy)).catch(() => {});
                    }
                    return response;
                })
                .catch(async () => {
                    const cached = await caches.match(event.request);
                    if (cached) return cached;
                    if (event.request.mode === 'navigate') {
                        const indexCached = await caches.match('/');
                        if (indexCached) return indexCached;
                    }
                    return new Response('Offline', { status: 503, statusText: 'Offline' });
                })
        );
    }
});

self.addEventListener('push', (event) => {
    let payload = {
        title: 'TARS - Antigravity',
        body: 'Nuevo mensaje recibido',
        url: '/',
        voice_muted: false
    };
    if (event.data) {
        try {
            payload = Object.assign(payload, event.data.json());
        } catch (e) {
            payload.body = event.data.text();
        }
    }
    const notifTag = 'tars-active-notification';
    const isMuted = Boolean(payload.voice_muted);
    const options = {
        body: payload.body,
        icon: '/static/icon-192.png',
        badge: '/static/icon-192.png',
        vibrate: [300, 120, 300, 120, 400],
        requireInteraction: false,
        tag: notifTag,
        renotify: true,
        actions: [
            {
                action: 'open',
                title: 'Abrir TARS'
            },
            {
                action: 'toggle_voice',
                title: isMuted ? 'Activar voz' : 'Silenciar voz'
            },
            {
                action: 'unsubscribe',
                title: 'Dar de baja avisos'
            }
        ],
        data: {
            url: payload.url || '/',
            voice_muted: isMuted
        }
    };
    event.waitUntil(
        self.registration.showNotification(payload.title, options)
    );
});

self.addEventListener('notificationclick', (event) => {
    const rawTargetUrl = (event.notification.data && event.notification.data.url) || '/';
    const targetUrl = (typeof rawTargetUrl === 'string' && rawTargetUrl.startsWith('/') && !rawTargetUrl.startsWith('//')) ? rawTargetUrl : '/';

    if (event.action === 'unsubscribe') {
        event.notification.close();
        event.waitUntil(
            self.registration.pushManager.getSubscription().then((sub) => {
                if (sub) {
                    fetch('/api/push_unsubscribe', {
                        method: 'POST',
                        credentials: 'same-origin',
                        headers: { 'Content-Type': 'application/json' },
                        body: JSON.stringify({ endpoint: sub.endpoint })
                    }).catch(() => {});
                    return sub.unsubscribe().catch(() => {});
                }
            })
        );
        return;
    }

    if (event.action === 'toggle_voice') {
        event.notification.close();
        event.waitUntil(
            fetch('/api/toggle_mobile_voice', { method: 'POST', credentials: 'same-origin' })
                .then((r) => r.json())
                .then((data) => {
                    const muted = Boolean(data && data.mobile_voice_muted);
                    return clients.matchAll({ type: 'window', includeUncontrolled: true }).then((clientList) => {
                        for (const client of clientList) {
                            client.postMessage({
                                type: 'SET_MOBILE_VOICE_MUTE',
                                muted: muted
                            });
                        }
                        return self.registration.showNotification(
                            muted ? 'Voz del celular desactivada' : 'Voz del celular activada',
                            {
                                body: muted
                                    ? 'TARS no hablara en voz alta al llegar respuestas.'
                                    : 'TARS volvera a leer las respuestas por voz.',
                                icon: '/static/icon-192.png',
                                badge: '/static/icon-192.png',
                                tag: 'tars-voice-status',
                                silent: true
                            }
                        );
                    });
                })
                .catch(() => {})
        );
        return;
    }

    event.notification.close();
    event.waitUntil(
        clients.matchAll({ type: 'window', includeUncontrolled: true }).then((clientList) => {
            for (const client of clientList) {
                if ('focus' in client) {
                    return client.focus();
                }
            }
            if (clients.openWindow) {
                return clients.openWindow(targetUrl);
            }
        })
    );
});
