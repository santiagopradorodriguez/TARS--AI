(function cleanAuthQueryParams() {
    try {
        const url = new URL(window.location.href);
        if (url.searchParams.has('token') || url.searchParams.has('fp')) {
            url.searchParams.delete('token');
            url.searchParams.delete('fp');
            const clean = url.pathname + (url.search ? url.search : '') + url.hash;
            window.history.replaceState({}, document.title, clean);
        }
    } catch (e) {}
})();


function scrollChatToBottom(force = false) {
    if (!chatContainer) return;
    const threshold = 180;
    const isNearBottom = (chatContainer.scrollHeight - chatContainer.scrollTop - chatContainer.clientHeight) <= threshold;
    if (force || isNearBottom) {
        chatContainer.scrollTop = chatContainer.scrollHeight;
    }
}

function updateProcessingBubble(info) {
    let bubble = document.getElementById('processing-bubble');
    if (!bubble) {
        bubble = document.createElement('div');
        bubble.id = 'processing-bubble';
        bubble.className = 'message assistant processing-card';
        chatContainer.appendChild(bubble);
    }

    const stepsCount = info.steps_count || 1;
    const actionText = escapeHtml(info.tool_action || info.thought || 'Procesando...');
    const detailHtml = info.tool_detail ? `<div class="proc-detail">${escapeHtml(info.tool_detail)}</div>` : '';

    let stepsListHtml = '';
    if (Array.isArray(info.recent_steps) && info.recent_steps.length > 0) {
        const items = info.recent_steps.map((st, idx) => {
            const isLast = (idx === info.recent_steps.length - 1);
            const icon = isLast ? '>' : 'OK';
            return `<div class="proc-step-item ${isLast ? 'current' : 'done'}">${icon} ${escapeHtml(st)}</div>`;
        }).join('');
        stepsListHtml = `<div class="processing-thought-box">${items}</div>`;
    } else {
        stepsListHtml = `<div class="processing-thought-box">${actionText}</div>`;
    }

    bubble.innerHTML = `
        <div class="processing-card-header">
            <div class="processing-header-left">
                <span class="processing-pulse"></span>
                <span class="processing-title">Laburando (Paso ${stepsCount})...</span>
            </div>
            <button type="button" class="proc-stop-inline-btn" title="Cortar procesamiento de inmediato">
                <svg viewBox="0 0 24 24" width="13" height="13" fill="currentColor"><path d="M6 6h12v12H6z"/></svg>
                Cortar
            </button>
        </div>
        ${stepsListHtml}
        <div class="processing-tool-box">
            <span class="proc-badge">Ahora</span>
            <span>${actionText}</span>
            ${detailHtml}
        </div>
    `;

    const inlineStopBtn = bubble.querySelector('.proc-stop-inline-btn');
    if (inlineStopBtn) {
        inlineStopBtn.addEventListener('click', (ev) => {
            ev.preventDefault();
            ev.stopPropagation();
            if (typeof window.cancelCurrentProcessing === 'function') {
                window.cancelCurrentProcessing();
            }
        });
    }

    scrollChatToBottom(false);
}

function removeProcessingBubble() {
    const bubble = document.getElementById('processing-bubble');
    if (bubble) {
        bubble.remove();
    }
}

// Helpers de formato y Markdown para TARS Movil
function escapeHtml(str) {
    return str
        .replace(/&/g, '&amp;')
        .replace(/</g, '&lt;')
        .replace(/>/g, '&gt;')
        .replace(/"/g, '&quot;')
        .replace(/'/g, '&#039;');
}

const isAndroidApp = Boolean(window.AndroidBridge || (navigator.userAgent && navigator.userAgent.includes('TARS-Android-Shell')));

function triggerFileDownload(url, filename) {
    if (!url) return;

    let cleanUrl = url;
    if (cleanUrl.startsWith('file:///api/')) {
        cleanUrl = '/' + cleanUrl.replace(/^file:\/\/\/?/, '');
    } else if (cleanUrl.startsWith('file://')) {
        cleanUrl = `/api/download?path=${encodeURIComponent(cleanUrl.replace(/^file:\/\//, ''))}`;
    }

    // Convertir SIEMPRE a URL absoluta con protocolo y host completo
    let absoluteUrl;
    try {
        absoluteUrl = new URL(cleanUrl, window.location.href).href;
    } catch (e) {
        absoluteUrl = cleanUrl;
    }

    let safeName = filename;
    if (!safeName || safeName === 'download_app' || safeName === 'download') {
        if (cleanUrl.includes('download_app') || cleanUrl.includes('.apk')) {
            safeName = 'TARS-Assistant.apk';
        } else {
            safeName = 'archivo';
        }
    }

    const sep = absoluteUrl.includes('?') ? '&' : '?';
    const finalUrl = `${absoluteUrl}${sep}_dl=${Date.now()}`;

    // Feedback visual en la tarjeta de archivo correspondiente
    const fileLabels = document.querySelectorAll('.file-card .file-name');
    fileLabels.forEach(lbl => {
        if (safeName && lbl.innerText.includes(safeName)) {
            const original = lbl.innerText;
            lbl.innerText = `Descargando ${safeName}...`;
            setTimeout(() => { lbl.innerText = original; }, 2500);
        }
    });

    if (typeof showWhatsAppToast === 'function') {
        showWhatsAppToast('DESCARGANDO ARCHIVO', `${safeName} iniciando descarga...`);
    }

    // 1. Si la app nativa tiene puente nativo downloadFile (v1.0.6+)
    if (window.AndroidBridge && typeof window.AndroidBridge.downloadFile === 'function') {
        window.AndroidBridge.downloadFile(finalUrl, safeName);
        return;
    }

    // 2. Si estamos dentro del shell nativo de Android (WebView)
    if (isAndroidApp) {
        const tempLink = document.createElement('a');
        tempLink.href = finalUrl;
        tempLink.download = safeName;
        document.body.appendChild(tempLink);
        tempLink.click();
        setTimeout(() => {
            try { document.body.removeChild(tempLink); } catch (e) {}
        }, 1200);
        return;
    }

    // 3. En navegador estándar (Chrome PC o celular)
    try {
        let iframe = document.getElementById('tars-dl-frame');
        if (!iframe) {
            iframe = document.createElement('iframe');
            iframe.id = 'tars-dl-frame';
            iframe.style.position = 'fixed';
            iframe.style.top = '-9999px';
            iframe.style.left = '-9999px';
            iframe.style.width = '1px';
            iframe.style.height = '1px';
            iframe.style.border = 'none';
            document.body.appendChild(iframe);
        }
        iframe.src = finalUrl;
    } catch (e) {
        const fallbackLink = document.createElement('a');
        fallbackLink.href = finalUrl;
        if (filename) fallbackLink.download = filename;
        document.body.appendChild(fallbackLink);
        fallbackLink.click();
        setTimeout(() => {
            try { document.body.removeChild(fallbackLink); } catch (e2) {}
        }, 1200);
    }
}

function copyTextToClipboard(text) {
    if (navigator.clipboard && typeof navigator.clipboard.writeText === 'function') {
        return navigator.clipboard.writeText(text);
    }
    return new Promise((resolve, reject) => {
        try {
            const ta = document.createElement('textarea');
            ta.value = text;
            ta.setAttribute('readonly', '');
            ta.style.position = 'fixed';
            ta.style.opacity = '0';
            document.body.appendChild(ta);
            ta.select();
            const ok = document.execCommand('copy');
            document.body.removeChild(ta);
            if (ok) resolve();
            else reject(new Error('copy_failed'));
        } catch (err) {
            reject(err);
        }
    });
}

function renderModalLoading(container, message) {
    if (!container) return;
    container.innerHTML = `
        <div class="loading-chats">
            <div class="loading-spinner" aria-hidden="true"></div>
            <span>${escapeHtml(String(message || 'Cargando...'))}</span>
        </div>
    `;
}

function renderModalError(container, message, onRetry) {
    if (!container) return;
    container.innerHTML = '';
    const box = document.createElement('div');
    box.className = 'empty-chats error-state';
    const msgEl = document.createElement('span');
    msgEl.innerText = message || 'Error conectando con el servidor';
    box.appendChild(msgEl);
    if (typeof onRetry === 'function') {
        const retryBtn = document.createElement('button');
        retryBtn.type = 'button';
        retryBtn.className = 'modal-retry-btn';
        retryBtn.innerText = 'Reintentar';
        retryBtn.addEventListener('click', () => onRetry());
        box.appendChild(retryBtn);
    }
    container.appendChild(box);
}

function showExternalLinkModal(url) {
    let modal = document.getElementById('external-link-modal');
    if (!modal) {
        modal = document.createElement('div');
        modal.id = 'external-link-modal';
        modal.className = 'modal-backdrop';
        modal.setAttribute('role', 'dialog');
        modal.setAttribute('aria-modal', 'true');
        modal.setAttribute('aria-label', 'Enlace externo');
        modal.innerHTML = `
            <div class="modal-card">
                <div class="modal-header">
                    <h3>Enlace externo</h3>
                    <button type="button" class="modal-close-btn" id="close-ext-link-modal" aria-label="Cerrar">&times;</button>
                </div>
                <div class="modal-body">
                    <p class="ext-link-hint">Vas a abrir un enlace externo:</p>
                    <div id="ext-link-display" class="ext-link-display"></div>
                    <div class="ext-link-actions">
                        <button type="button" id="ext-copy-link-btn" class="modal-btn secondary">Copiar enlace</button>
                        <button type="button" id="ext-open-link-btn" class="modal-btn primary">Abrir en navegador</button>
                    </div>
                </div>
            </div>
        `;
        document.body.appendChild(modal);

        modal.querySelector('#close-ext-link-modal').addEventListener('click', () => {
            modal.classList.remove('active');
        });
        modal.addEventListener('click', (e) => {
            if (e.target === modal) modal.classList.remove('active');
        });

        const copyBtn = modal.querySelector('#ext-copy-link-btn');
        copyBtn.addEventListener('click', async () => {
            const targetUrl = modal.dataset.url || '';
            if (!targetUrl) return;
            try {
                await copyTextToClipboard(targetUrl);
                copyBtn.innerText = 'Copiado';
                setTimeout(() => { copyBtn.innerText = 'Copiar enlace'; }, 2000);
                if (typeof showWhatsAppToast === 'function') {
                    showWhatsAppToast('ENLACE COPIADO', 'Pegalo en Chrome para abrirlo.');
                }
            } catch (e) {
                prompt('Copia este enlace:', targetUrl);
            }
        });

        const openBtn = modal.querySelector('#ext-open-link-btn');
        openBtn.addEventListener('click', () => {
            const targetUrl = modal.dataset.url || '';
            modal.classList.remove('active');
            if (!targetUrl) return;
            try {
                const isHttp = /^http:\/\//i.test(targetUrl);
                const scheme = isHttp ? 'http' : 'https';
                const cleanUrl = targetUrl.replace(/^https?:\/\//i, '');
                window.location.href = `intent://${cleanUrl}#Intent;scheme=${scheme};action=android.intent.action.VIEW;end;`;
            } catch (e) {
                window.location.href = targetUrl;
            }
        });
    }

    modal.dataset.url = url || '';
    const display = modal.querySelector('#ext-link-display');
    if (display) display.innerText = url || '';

    modal.classList.add('active');
}

window.copyCode = function(btn) {
    const wrapper = btn ? btn.closest('.code-block-wrapper') : null;
    const codeEl = wrapper ? wrapper.querySelector('code') : null;
    if (!codeEl) return;
    const code = codeEl.innerText;
    copyTextToClipboard(code).then(() => {
        const oldText = btn.innerText;
        btn.innerText = 'Copiado';
        if (navigator.vibrate) navigator.vibrate(30);
        setTimeout(() => { btn.innerText = oldText; }, 2000);
    }).catch(() => {
        if (typeof showWhatsAppToast === 'function') {
            showWhatsAppToast('Portapapeles', 'No se pudo copiar automaticamente.');
        }
    });
};

function renderMarkdown(text) {
    if (!text) return '';

    // 1. Extraer bloques de codigo multilinea
    const codeBlocks = [];
    const codeRegex = new RegExp('```([a-zA-Z0-9_-]*)[\\r\\n]+([\\s\\S]*?)```', 'g');
    let processed = text.replace(codeRegex, (match, lang, code) => {
        const id = '___CODEBLOCK_' + codeBlocks.length + '___';
        const escapedCode = escapeHtml(code.trim());
        const langLabel = lang ? '<span class="code-lang">' + escapeHtml(lang) + '</span>' : '<span class="code-lang">codigo</span>';
        codeBlocks.push(
            '<div class="code-block-wrapper">' +
                '<div class="code-header">' +
                    langLabel +
                    '<button type="button" class="copy-code-btn">Copiar</button>' +
                '</div>' +
                '<pre><code>' + escapedCode + '</code></pre>' +
            '</div>'
        );
        return id;
    });

    // 2. Escapar HTML del texto general
    processed = escapeHtml(processed);

    // 3. Codigo inline
    processed = processed.replace(/`([^`]+)`/g, '<code class="inline-code">$1</code>');

    // 4. Encabezados
    processed = processed.replace(/^### (.*$)/gim, '<h4>$1</h4>');
    processed = processed.replace(/^## (.*$)/gim, '<h3>$1</h3>');
    processed = processed.replace(/^# (.*$)/gim, '<h2>$1</h2>');

    // 5. Negrita e italica
    processed = processed.replace(/\*\*([^*]+)\*\*/g, '<strong>$1</strong>');
    processed = processed.replace(/\*([^*]+)\*/g, '<em>$1</em>');
    processed = processed.replace(/__([^_]+)__/g, '<strong>$1</strong>');

    // 6. Citas
    processed = processed.replace(/^&gt; (.*$)/gim, '<blockquote>$1</blockquote>');

    // 7. Lineas horizontales
    processed = processed.replace(/^---$/gim, '<hr>');

    // 8. Listas simples (agrupadas en <ul>)
    processed = processed.replace(/^\s*[-*]\s+(.*)$/gim, '<li>$1</li>');
    processed = processed.replace(/^\s*\d+\.\s+(.*)$/gim, '<li>$1</li>');
    processed = processed.replace(/(?:<li>[\s\S]*?<\/li>\n?)+/g, (block) => {
        return '<ul>' + block.replace(/\n/g, '') + '</ul>';
    });

    // 9. Links markdown [texto](url) y archivos file://
    processed = processed.replace(/\[(.*?)\]\((https?:\/\/[^\)]+)\)/g, (match, label, url) => {
        return `<a href="${url}" class="chat-external-link" rel="noopener noreferrer">${label}</a>`;
    });
    processed = processed.replace(/\[(.*?)\]\(file:\/\/(\/[^\)\s#]+)(?:#[^\)\s]*)?\)/g, (m, label, fpath) => {
        const fname = fpath.split('/').pop() || 'archivo';
        return `<a href="/api/download?path=${encodeURIComponent(fpath)}" download="${escapeHtml(fname)}" class="inline-file-link" title="Descargar archivo">${label} [Descargar]</a>`;
    });
    // Auto-link URLs sueltas http:// o https:// (sin capturar puntuacion final)
    processed = processed.replace(/(^|[^"'>])(https?:\/\/[^\s<>\)]+)/g, (match, prefix, rawUrl) => {
        const cleanUrl = rawUrl.replace(/[.,;:!?]+$/, '');
        const trailing = rawUrl.slice(cleanUrl.length);
        return `${prefix}<a href="${cleanUrl}" class="chat-external-link" rel="noopener noreferrer">${cleanUrl}</a>${trailing}`;
    });

    // 10. Parrafos y saltos de linea
    processed = processed.replace(/\n{2,}/g, '</p><p>');
    processed = processed.replace(/\n/g, '<br>');
    processed = '<p>' + processed + '</p>';

    // Limpieza de etiquetas de bloque envueltas en <p>
    processed = processed.replace(/<p><\/p>/g, '');
    processed = processed.replace(/<p>(<h[2-4]>.*?<\/h[2-4]>)<\/p>/g, '$1');
    processed = processed.replace(/<p>(<ul>[\s\S]*?<\/ul>)<\/p>/g, '$1');
    processed = processed.replace(/<p>(<div class="code-block-wrapper">[\s\S]*?<\/div>)<\/p>/g, '$1');
    processed = processed.replace(/<p>(<blockquote>[\s\S]*?<\/blockquote>)<\/p>/g, '$1');

    // 11. Restaurar bloques de codigo (funcion callback evita interpretacion de $& / $1)
    codeBlocks.forEach((block, idx) => {
        processed = processed.replace('___CODEBLOCK_' + idx + '___', () => block);
    });

    return processed;
}

// Desbloquear audio en movil y mantener viva la ejecucion en segundo plano (con Chrome minimizado)
let audioUnlocked = false;
let bgKeepAliveAudio = null;

function updateMediaSessionNotification(textPreview) {
    // Solo actualizar si hay audio real de TARS reproduciéndose
    if ('mediaSession' in navigator && currentAudio && !currentAudio.paused) {
        try {
            const chatName = (typeof currentChatTitle !== 'undefined' && currentChatTitle && currentChatTitle.innerText)
                ? currentChatTitle.innerText
                : 'Antigravity';
            navigator.mediaSession.metadata = new MediaMetadata({
                title: textPreview || 'TARS Respondiendo',
                artist: `TARS • ${chatName}`,
                album: 'Antigravity Móvil',
                artwork: [
                    { src: '/static/icon-192.png', sizes: '192x192', type: 'image/png' },
                    { src: '/static/icon-512.png', sizes: '512x512', type: 'image/png' }
                ]
            });
        } catch (e) {}
    }
}

function unlockMobileAudio() {
    if (!audioUnlocked) {
        // WAV silencioso de 1 segundo en loop para mantener el proceso vivo sin generar tarjeta multimedia en la barra de Chrome
        bgKeepAliveAudio = new Audio("data:audio/wav;base64,UklGRigAAABXQVZFZm10IBIAAAABAAEARKwAAIhYAQACABAAAABkYXRhAgAAAAEA");
        bgKeepAliveAudio.loop = true;
        bgKeepAliveAudio.volume = 0.01;
        bgKeepAliveAudio.play().then(() => {
            audioUnlocked = true;
        }).catch(() => {});
    }
}
document.addEventListener('touchstart', unlockMobileAudio, { passive: true });
document.addEventListener('click', unlockMobileAudio, { passive: true });

let isRecording = false;
let mediaRecorder = null;
let audioChunks = [];
let recordStartTime = 0;

const chatContainer = document.getElementById('chat-container');
const textInput = document.getElementById('text-input');
const sendBtn = document.getElementById('send-btn');
const micBtn = document.getElementById('mic-btn');
const micStatusLabel = document.getElementById('mic-status-label');

// Gestor de Audio Unificado (Pausa / Reanudar / Detener y anti-solapamiento)
let currentAudio = null;
let currentAudioBtn = null;
let currentAudioUrl = null;

const audioControlBar = document.getElementById('audio-control-bar');
const audioStatusText = document.getElementById('audio-status-text');
const audioPauseBtn = document.getElementById('audio-pause-btn');
const audioStopBtn = document.getElementById('audio-stop-btn');
const pauseIcon = document.getElementById('pause-icon');
const playIcon = document.getElementById('play-icon');

function stopCurrentAudio() {
    if (currentAudio) {
        try {
            currentAudio.pause();
            currentAudio.currentTime = 0;
            currentAudio.src = '';
            currentAudio.load();
        } catch (e) {}
        currentAudio = null;
    }
    if (currentAudioBtn) {
        currentAudioBtn.classList.remove('playing', 'paused');
        currentAudioBtn.querySelector('span').innerText = 'Escuchar respuesta';
        currentAudioBtn = null;
    }
    currentAudioUrl = null;
    if (audioControlBar) {
        audioControlBar.classList.add('hidden');
    }
    if ('mediaSession' in navigator) {
        try {
            navigator.mediaSession.metadata = null;
            navigator.mediaSession.playbackState = 'none';
        } catch (e) {}
    }
}

function pauseCurrentAudio() {
    if (currentAudio && !currentAudio.paused) {
        currentAudio.pause();
        if (pauseIcon) pauseIcon.style.display = 'none';
        if (playIcon) playIcon.style.display = 'inline';
        if (audioStatusText) audioStatusText.innerText = 'Voz pausada';
        if (currentAudioBtn) {
            currentAudioBtn.classList.remove('playing');
            currentAudioBtn.classList.add('paused');
            currentAudioBtn.querySelector('span').innerText = 'Reanudar voz';
        }
        if ('mediaSession' in navigator) {
            try {
                navigator.mediaSession.playbackState = 'paused';
            } catch (e) {}
        }
    }
}

function resumeCurrentAudio() {
    if (currentAudio && currentAudio.paused) {
        currentAudio.play().then(() => {
            if (pauseIcon) pauseIcon.style.display = 'inline';
            if (playIcon) playIcon.style.display = 'none';
            if (audioStatusText) audioStatusText.innerText = 'Elena hablando...';
            if (currentAudioBtn) {
                currentAudioBtn.classList.remove('paused');
                currentAudioBtn.classList.add('playing');
                currentAudioBtn.querySelector('span').innerText = 'Pausar voz';
            }
            if ('mediaSession' in navigator) {
                try {
                    navigator.mediaSession.playbackState = 'playing';
                } catch (e) {}
            }
        }).catch(() => {});
    }
}

function playAudioUrl(url, sourceBtn = null) {
    if (!url) return;

    // Si tocamos el boton del audio que ya esta sonando: toggle pausa/reanudar
    if (currentAudio && currentAudioUrl === url) {
        if (currentAudio.paused) {
            resumeCurrentAudio();
        } else {
            pauseCurrentAudio();
        }
        return;
    }

    // Detener cualquier audio que estuviera sonando previamente
    stopCurrentAudio();

    const audio = new Audio(url);
    currentAudio = audio;
    currentAudioUrl = url;
    currentAudioBtn = sourceBtn;

    audio.onended = () => {
        stopCurrentAudio();
    };

    audio.onerror = () => {
        stopCurrentAudio();
    };

    audio.play().then(() => {
        if (audioControlBar) {
            audioControlBar.classList.remove('hidden');
            if (pauseIcon) pauseIcon.style.display = 'inline';
            if (playIcon) playIcon.style.display = 'none';
            if (audioStatusText) audioStatusText.innerText = 'Elena hablando...';
        }
        if (sourceBtn) {
            sourceBtn.classList.remove('paused');
            sourceBtn.classList.add('playing');
            sourceBtn.querySelector('span').innerText = 'Pausar voz';
        }
        if ('mediaSession' in navigator) {
            try {
                navigator.mediaSession.metadata = new MediaMetadata({
                    title: 'TARS Respondiendo',
                    artist: 'TARS • Elena',
                    album: 'Antigravity',
                    artwork: [
                        { src: '/static/icon-192.png', sizes: '192x192', type: 'image/png' },
                        { src: '/static/icon-512.png', sizes: '512x512', type: 'image/png' }
                    ]
                });
                navigator.mediaSession.playbackState = 'playing';
            } catch (e) {}
        }
    }).catch(err => {
        console.log("Autoplay requiere tocar la pantalla al menos una vez:", err);
        stopCurrentAudio();
    });
}

if (audioPauseBtn) {
    audioPauseBtn.addEventListener('click', (e) => {
        e.preventDefault();
        if (currentAudio) {
            if (currentAudio.paused) {
                resumeCurrentAudio();
            } else {
                pauseCurrentAudio();
            }
        }
    });
}

if (audioStopBtn) {
    audioStopBtn.addEventListener('click', (e) => {
        e.preventDefault();
        stopCurrentAudio();
    });
}

function clearUserCancelChips() {
    document.querySelectorAll('.user-cancel-chip').forEach(btn => btn.remove());
}

function appendMessage(sender, text, media = null, audioUrl = null, autoPlay = true) {
    if (sender === 'assistant') {
        clearUserCancelChips();
    }

    const msgDiv = document.createElement('div');
    msgDiv.className = `message ${sender}`;

    const contentDiv = document.createElement('div');
    contentDiv.className = 'message-content';

    if (sender === 'assistant') {
        contentDiv.innerHTML = renderMarkdown(text);
        if (navigator.vibrate && autoPlay) {
            navigator.vibrate([40, 60, 40]);
        }
    } else {
        const p = document.createElement('p');
        p.innerText = text;
        contentDiv.appendChild(p);
    }

    const mediaList = Array.isArray(media) ? [...media] : [];
    if (sender === 'assistant' && text) {
        const existingNames = new Set(mediaList.map(m => m && m.name).filter(Boolean));
        const fileLinkRe = /file:\/\/(\/[^\)\s#"<>`]+)/g;
        let m;
        while ((m = fileLinkRe.exec(text)) !== null) {
            const rawP = decodeURIComponent(m[1]).split('#')[0].trim();
            const fname = rawP.split('/').pop();
            if (fname && !existingNames.has(fname)) {
                existingNames.add(fname);
                mediaList.push({
                    type: 'file',
                    url: `/api/download?path=${encodeURIComponent(rawP)}`,
                    name: fname
                });
            }
        }
    }

    if (mediaList.length > 0) {
        const mediaContainer = document.createElement('div');
        mediaContainer.className = 'media-container';

        const toInlineMediaUrl = (rawUrl) => {
            if (!rawUrl) return '';
            if (rawUrl.startsWith('/api/download?') && !/[?&]inline=1(&|$)/.test(rawUrl)) {
                return `${rawUrl}&inline=1`;
            }
            return rawUrl;
        };
        const toDownloadUrl = (item) => {
            if (item && item.download_url) return item.download_url;
            const rawUrl = (item && item.url) || '';
            return rawUrl.replace(/([?&])inline=1(&?)/, (m, p1, p2) => (p2 ? p1 : ''));
        };

        mediaList.forEach(item => {
            const fname = item.name || 'archivo';
            const isImageFile = item.type === 'image' || /\.(png|jpe?g|gif|webp|bmp|avif)$/i.test(fname);
            const isVideoFile = item.type === 'video' || /\.(mp4|webm|mov|mkv|m4v|ogv)$/i.test(fname);
            const isAudioFile = item.type === 'audio' || /\.(wav|mp3|ogg|m4a|flac|aac|opus)$/i.test(fname);

            if (isImageFile) {
                const imgUrl = toInlineMediaUrl(item.url);
                const img = document.createElement('img');
                img.src = imgUrl;
                img.className = 'media-image';
                img.loading = 'lazy';
                img.addEventListener('click', () => window.open(imgUrl, '_blank'));
                mediaContainer.appendChild(img);
            } else if (isVideoFile || isAudioFile || item.type === 'file') {
                const wrapper = document.createElement('div');
                wrapper.style.display = 'flex';
                wrapper.style.flexDirection = 'column';
                wrapper.style.gap = '6px';

                if (isVideoFile) {
                    const videoEl = document.createElement('video');
                    videoEl.controls = true;
                    videoEl.playsInline = true;
                    videoEl.preload = 'metadata';
                    videoEl.className = 'media-video';
                    videoEl.src = toInlineMediaUrl(item.url);
                    wrapper.appendChild(videoEl);
                } else if (isAudioFile) {
                    const audioEl = document.createElement('audio');
                    audioEl.controls = true;
                    audioEl.preload = 'metadata';
                    audioEl.src = toInlineMediaUrl(item.url);
                    audioEl.style.width = '100%';
                    audioEl.style.height = '36px';
                    wrapper.appendChild(audioEl);
                }

                const dlUrl = toDownloadUrl(item);
                const a = document.createElement('a');
                a.href = dlUrl;
                a.className = 'file-card';
                a.download = fname;
                a.innerHTML = `
                    <div class="file-info">
                        <svg viewBox="0 0 24 24" width="18" height="18" fill="currentColor">
                            <path d="M14 2H6c-1.1 0-1.99.9-1.99 2L4 20c0 1.1.89 2 1.99 2H18c1.1 0 2-.9 2-2V8l-6-6zm2 16H8v-2h8v2zm0-4H8v-2h8v2zm-3-5V3.5L18.5 9H13z"/>
                        </svg>
                        <span class="file-name">Descargar ${escapeHtml(String(fname || ""))}</span>
                    </div>
                    <svg viewBox="0 0 24 24" width="16" height="16" fill="currentColor">
                        <path d="M19 9h-4V3H9v6H5l7 7 7-7zM5 18v2h14v-2H5z"/>
                    </svg>
                `;
                a.addEventListener('click', (e) => {
                    e.preventDefault();
                    e.stopPropagation();
                    triggerFileDownload(dlUrl, fname);
                });
                wrapper.appendChild(a);
                mediaContainer.appendChild(wrapper);
            }
        });
        contentDiv.appendChild(mediaContainer);
    }

    if (audioUrl) {
        const audioBtn = document.createElement('button');
        audioBtn.type = 'button';
        audioBtn.className = 'audio-player-btn';
        audioBtn.innerHTML = `
            <svg viewBox="0 0 24 24" width="14" height="14" fill="currentColor">
                <path d="M3 9v6h4l5 5V4L7 9H3zm13.5 3c0-1.77-1.02-3.29-2.5-4.03v8.05c1.48-.73 2.5-2.25 2.5-4.02zM14 3.23v2.06c2.89.86 5 3.54 5 6.71s-2.11 5.85-5 6.71v2.06c4.01-.91 7-4.49 7-8.77s-2.99-7.86-7-8.77z"/>
            </svg>
            <span>Escuchar respuesta</span>
        `;
        audioBtn.addEventListener('click', () => {
            playAudioUrl(audioUrl, audioBtn);
        });
        contentDiv.appendChild(audioBtn);

        // Auto-reproducir por voz si corresponde y la voz en celular no está silenciada
        if (sender === 'assistant' && autoPlay && !isMobileVoiceMuted) {
            playAudioUrl(audioUrl, audioBtn);
        }
    }

    msgDiv.appendChild(contentDiv);
    chatContainer.appendChild(msgDiv);
    scrollChatToBottom(sender === 'user');
}

// ===== MANEJO DE ARCHIVOS Y DOCUMENTOS ADJUNTOS =====
const attachBtn = document.getElementById('attach-btn');
const fileInput = document.getElementById('file-input');
const attachmentPreviewBar = document.getElementById('attachment-preview-bar');
let pendingAttachments = [];
let previewObjectUrls = [];

function revokePreviewObjectUrls() {
    previewObjectUrls.forEach((u) => {
        try { URL.revokeObjectURL(u); } catch (e) {}
    });
    previewObjectUrls = [];
}

function renderAttachmentPreviews() {
    revokePreviewObjectUrls();
    if (attachBtn) {
        attachBtn.classList.toggle('has-files', pendingAttachments.length > 0);
    }
    if (!attachmentPreviewBar) return;
    if (pendingAttachments.length === 0) {
        attachmentPreviewBar.innerHTML = '';
        attachmentPreviewBar.classList.add('hidden');
        return;
    }
    attachmentPreviewBar.classList.remove('hidden');
    attachmentPreviewBar.innerHTML = '';
    pendingAttachments.forEach((file, index) => {
        const chip = document.createElement('div');
        chip.className = 'attachment-chip';

        if (file.type && file.type.startsWith('image/')) {
            const img = document.createElement('img');
            img.className = 'attachment-chip-thumb';
            const objUrl = URL.createObjectURL(file);
            previewObjectUrls.push(objUrl);
            img.src = objUrl;
            chip.appendChild(img);
        } else {
            const icon = document.createElement('span');
            icon.className = 'attachment-chip-icon';
            icon.innerHTML = `<svg viewBox="0 0 24 24" width="16" height="16" fill="currentColor"><path d="M14 2H6c-1.1 0-1.99.9-1.99 2L4 20c0 1.1.89 2 1.99 2H18c1.1 0 2-.9 2-2V8l-6-6zm2 16H8v-2h8v2zm0-4H8v-2h8v2zm-3-5V3.5L18.5 9H13z"/></svg>`;
            chip.appendChild(icon);
        }

        const name = document.createElement('span');
        name.className = 'attachment-chip-name';
        name.innerText = file.name;
        chip.appendChild(name);

        const removeBtn = document.createElement('button');
        removeBtn.type = 'button';
        removeBtn.className = 'attachment-chip-remove';
        removeBtn.setAttribute('aria-label', 'Quitar adjunto');
        removeBtn.innerHTML = '&times;';
        removeBtn.addEventListener('click', (e) => {
            e.stopPropagation();
            pendingAttachments.splice(index, 1);
            renderAttachmentPreviews();
        });
        chip.appendChild(removeBtn);

        attachmentPreviewBar.appendChild(chip);
    });
}

if (attachBtn && fileInput) {
    attachBtn.addEventListener('click', (e) => {
        e.preventDefault();
        fileInput.click();
    });
    fileInput.addEventListener('change', (e) => {
        if (e.target.files && e.target.files.length > 0) {
            for (const f of e.target.files) {
                pendingAttachments.push(f);
            }
            renderAttachmentPreviews();
            fileInput.value = '';
        }
    });
}

// ===== CONTROL DE CANCELACION DE GRABACION Y PROCESAMIENTO DE IA =====
const cancelProcBtn = document.getElementById('cancel-proc-btn');
const cancelProcLabel = document.getElementById('cancel-proc-label');
let recordingCancelled = false;
let activeFetchController = null;

window.cancelCurrentProcessing = async function() {
    if (navigator.vibrate) navigator.vibrate([80, 40, 80]);

    // 1. Si estaba grabando audio por micrófono: descartar sin enviar
    if (isRecording && mediaRecorder) {
        recordingCancelled = true;
        isRecording = false;
        micBtn.classList.remove('recording');
        if (cancelProcLabel) cancelProcLabel.innerText = 'Cortar';
        if (cancelProcBtn) cancelProcBtn.classList.remove('active-danger');
        micStatusLabel.innerText = '[Cancelado] Audio cancelado (no enviado)';
        try {
            mediaRecorder.stop();
        } catch (e) {}
        showWhatsAppToast('Grabación descartada', 'El mensaje de voz fue cancelado y no se envió.');
        return;
    }

    // 2. Si había un envío o transcripción en curso: abortarlo en cliente y servidor
    if (activeFetchController) {
        try {
            activeFetchController.abort();
        } catch (e) {}
        activeFetchController = null;
    }

    // 3. Detener voz actual y limpiar burbuja de pensamiento
    stopCurrentAudio();
    removeProcessingBubble();
    clearUserCancelChips();
    if (cancelProcBtn) cancelProcBtn.classList.remove('active-danger');
    if (cancelProcLabel) cancelProcLabel.innerText = 'Cortar';
    micStatusLabel.innerText = '[Deteniendo] Cortando procesamiento en PC...';

    try {
        await fetch('/api/cancel', { method: 'POST' });
        micStatusLabel.innerText = '[Detenido] Procesamiento detenido';
        showWhatsAppToast('Procesamiento cortado', 'Se detuvo la ejecución en Antigravity IDE.');
        setTimeout(() => {
            if (!isRecording && micStatusLabel.innerText.includes('detenido')) {
                micStatusLabel.innerText = 'Toca para hablar';
            }
        }, 2500);
    } catch (e) {
        micStatusLabel.innerText = 'Toca para hablar';
    }
};

if (cancelProcBtn) {
    cancelProcBtn.addEventListener('click', (e) => {
        e.preventDefault();
        window.cancelCurrentProcessing();
    });
}

async function sendTextMessage(text) {
    const trimmed = text.trim();
    if (!trimmed && pendingAttachments.length === 0) return;

    const filesToSend = [...pendingAttachments];
    pendingAttachments = [];
    renderAttachmentPreviews();

    // Crear previews en la burbuja de chat del usuario
    const userMedia = filesToSend.map(f => {
        if (f.type && f.type.startsWith('image/')) {
            return { type: 'image', url: URL.createObjectURL(f), name: f.name };
        }
        return { type: 'file', url: '#', name: f.name };
    });

    const userTextDisplay = trimmed || (filesToSend.length > 0 ? (filesToSend.length === 1 ? `[Archivo adjunto: ${filesToSend[0].name}]` : `[${filesToSend.length} archivos adjuntos]`) : '');
    appendMessage('user', userTextDisplay, userMedia.length > 0 ? userMedia : null);
    textInput.value = '';

    if (cancelProcBtn) cancelProcBtn.classList.add('active-danger');
    if (cancelProcLabel) cancelProcLabel.innerText = 'Cortar IA';

    activeFetchController = new AbortController();
    try {
        let resp;
        if (filesToSend.length > 0) {
            const formData = new FormData();
            formData.append('text', trimmed);
            formData.append('chat_id', activeChatId || '');
            filesToSend.forEach(f => formData.append('files', f));
            resp = await fetch('/api/chat', {
                method: 'POST',
                body: formData,
                signal: activeFetchController.signal
            });
        } else {
            resp = await fetch('/api/chat', {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({ 
                    text: trimmed,
                    chat_id: activeChatId || ''
                }),
                signal: activeFetchController.signal
            });
        }
        activeFetchController = null;
        const data = await resp.json().catch(() => ({}));
        if (!resp.ok) {
            if (cancelProcBtn) cancelProcBtn.classList.remove('active-danger');
            if (cancelProcLabel) cancelProcLabel.innerText = 'Cortar';
            appendMessage('assistant', data.error || `Error del servidor (${resp.status}) al enviar el mensaje.`, null, null, false);
            return;
        }
        if (data.sent_to_ide) {
            micStatusLabel.innerText = 'Antigravity procesando en PC...';
        } else if (data.reply) {
            appendMessage('assistant', data.reply, data.media, data.audio_url);
            if (cancelProcBtn) cancelProcBtn.classList.remove('active-danger');
            if (cancelProcLabel) cancelProcLabel.innerText = 'Cortar';
        } else if (data.error) {
            appendMessage('assistant', data.error, null, null, false);
            if (cancelProcBtn) cancelProcBtn.classList.remove('active-danger');
            if (cancelProcLabel) cancelProcLabel.innerText = 'Cortar';
        } else {
            if (cancelProcBtn) cancelProcBtn.classList.remove('active-danger');
            if (cancelProcLabel) cancelProcLabel.innerText = 'Cortar';
        }
    } catch (err) {
        activeFetchController = null;
        if (cancelProcBtn) cancelProcBtn.classList.remove('active-danger');
        if (cancelProcLabel) cancelProcLabel.innerText = 'Cortar';
        if (err && err.name === 'AbortError') return;
        appendMessage('assistant', 'Error de conexion al enviar el mensaje.', null, null, false);
    }
}

async function sendAudioBlob(blob) {
    const filesToSend = [...pendingAttachments];
    pendingAttachments = [];
    renderAttachmentPreviews();

    const userMedia = filesToSend.map(f => {
        if (f.type && f.type.startsWith('image/')) {
            return { type: 'image', url: URL.createObjectURL(f), name: f.name };
        }
        return { type: 'file', url: '#', name: f.name };
    });

    appendMessage('user', '[Mensaje de voz enviado]', userMedia.length > 0 ? userMedia : null);

    const formData = new FormData();
    formData.append('audio', blob, 'voice.webm');
    if (activeChatId) {
        formData.append('chat_id', activeChatId);
    }
    filesToSend.forEach(f => formData.append('files', f));

    if (cancelProcBtn) cancelProcBtn.classList.add('active-danger');
    if (cancelProcLabel) cancelProcLabel.innerText = 'Cortar IA';

    activeFetchController = new AbortController();
    try {
        micStatusLabel.innerText = 'Transcribiendo... (toca Cortar para anular)';
        const resp = await fetch('/api/audio', {
            method: 'POST',
            body: formData,
            signal: activeFetchController.signal
        });
        activeFetchController = null;
        const data = await resp.json().catch(() => ({}));

        if (!resp.ok) {
            if (cancelProcBtn) cancelProcBtn.classList.remove('active-danger');
            if (cancelProcLabel) cancelProcLabel.innerText = 'Cortar';
            appendMessage('assistant', data.error || `Error del servidor (${resp.status}) al procesar el audio.`, null, null, false);
            micStatusLabel.innerText = (typeof isWakeWordActive !== 'undefined' && isWakeWordActive) ? 'Di "Hola TARS" o toca para hablar' : 'Toca para hablar';
            if (typeof scheduleWakeWordRestart === 'function') scheduleWakeWordRestart(1000);
            return;
        }

        if (data.user_text) {
            // Reemplazar mensaje de usuario con el texto transcripto
            const msgs = document.querySelectorAll('.message.user');
            if (msgs.length > 0) {
                const pEl = msgs[msgs.length - 1].querySelector('p');
                if (pEl) pEl.innerText = data.user_text;
            }
        }

        if (data.cancelled) {
            if (cancelProcBtn) cancelProcBtn.classList.remove('active-danger');
            if (cancelProcLabel) cancelProcLabel.innerText = 'Cortar';
            micStatusLabel.innerText = 'Envio cancelado.';
            if (typeof scheduleWakeWordRestart === 'function') scheduleWakeWordRestart(1000);
            return;
        }

        if (data.sent_to_ide) {
            // Inyectado a Antigravity IDE
            micStatusLabel.innerText = 'Antigravity procesando en PC...';
        } else if (data.reply) {
            appendMessage('assistant', data.reply, data.media, data.audio_url);
            micStatusLabel.innerText = (typeof isWakeWordActive !== 'undefined' && isWakeWordActive) ? 'Di "Hola TARS" o toca para hablar' : 'Toca para hablar';
            if (cancelProcBtn) cancelProcBtn.classList.remove('active-danger');
            if (cancelProcLabel) cancelProcLabel.innerText = 'Cortar';
        } else {
            if (cancelProcBtn) cancelProcBtn.classList.remove('active-danger');
            if (cancelProcLabel) cancelProcLabel.innerText = 'Cortar';
            micStatusLabel.innerText = (typeof isWakeWordActive !== 'undefined' && isWakeWordActive) ? 'Di "Hola TARS" o toca para hablar' : 'Toca para hablar';
        }
        if (typeof scheduleWakeWordRestart === 'function') scheduleWakeWordRestart(1000);
    } catch (err) {
        activeFetchController = null;
        if (cancelProcBtn) cancelProcBtn.classList.remove('active-danger');
        if (cancelProcLabel) cancelProcLabel.innerText = 'Cortar';
        if (typeof scheduleWakeWordRestart === 'function') scheduleWakeWordRestart(1000);
        if (err && err.name === 'AbortError') return;
        appendMessage('assistant', 'Error al procesar el audio en la PC.', null, null, false);
        micStatusLabel.innerText = (typeof isWakeWordActive !== 'undefined' && isWakeWordActive) ? 'Di "Hola TARS" o toca para hablar' : 'Toca para hablar';
    }
}

async function startRecording() {
    if (isRecording) return;
    if (typeof stopWakeWordListening === 'function') stopWakeWordListening();
    if (navigator.vibrate) navigator.vibrate(35);
    try {
        const stream = await navigator.mediaDevices.getUserMedia({ audio: true });
        mediaRecorder = new MediaRecorder(stream);
        audioChunks = [];
        recordingCancelled = false;

        mediaRecorder.ondataavailable = (event) => {
            if (event.data.size > 0) {
                audioChunks.push(event.data);
            }
        };

        mediaRecorder.onstop = () => {
            stream.getTracks().forEach(track => track.stop());
            if (recordingCancelled) {
                audioChunks = [];
                recordingCancelled = false;
                if (typeof scheduleWakeWordRestart === 'function') scheduleWakeWordRestart(1000);
                return;
            }
            const audioBlob = new Blob(audioChunks, { type: 'audio/webm' });
            if (audioChunks.length > 0) {
                sendAudioBlob(audioBlob);
            } else {
                if (typeof scheduleWakeWordRestart === 'function') scheduleWakeWordRestart(1000);
            }
        };

        mediaRecorder.start();
        isRecording = true;
        recordStartTime = Date.now();
        micBtn.classList.add('recording');
        if (cancelProcBtn) cancelProcBtn.classList.add('active-danger');
        if (cancelProcLabel) cancelProcLabel.innerText = 'Cancelar';
        micStatusLabel.innerText = 'Escuchando... Toca mic para enviar o Cancelar';
    } catch (err) {
        if (typeof scheduleWakeWordRestart === 'function') scheduleWakeWordRestart(1500);
        if (micStatusLabel) micStatusLabel.innerText = 'Permiso de microfono requerido';
        showWhatsAppToast('Microfono bloqueado', 'Habilita el permiso de microfono y HTTPS para grabar voz.');
    }
}

function stopRecording() {
    if (!isRecording || !mediaRecorder) return;
    isRecording = false;
    micBtn.classList.remove('recording');
    micStatusLabel.innerText = 'Enviando...';
    mediaRecorder.stop();
}

// Toggle grabacion al hacer clic
micBtn.addEventListener('click', (e) => {
    e.preventDefault();
    if (!isRecording) {
        startRecording();
    } else {
        stopRecording();
    }
});

// Envio de texto
sendBtn.addEventListener('click', () => {
    sendTextMessage(textInput.value);
});

textInput.addEventListener('keydown', (e) => {
    if (e.key === 'Enter') {
        sendTextMessage(textInput.value);
    }
});

// Control de Silencio de Voz en el Celular (desde la app y desde la notificación)
const mobileVoiceToggleBtn = document.getElementById('mobile-voice-toggle-btn');
const mobileVoiceOnIcon = document.getElementById('mobile-voice-on-icon');
const mobileVoiceOffIcon = document.getElementById('mobile-voice-off-icon');
const mobileVoiceLabel = document.getElementById('mobile-voice-label');
let isMobileVoiceMuted = localStorage.getItem('tars_mobile_voice_muted') === 'true';

function updateMobileVoiceUI(muted) {
    isMobileVoiceMuted = !!muted;
    localStorage.setItem('tars_mobile_voice_muted', isMobileVoiceMuted ? 'true' : 'false');
    if (isMobileVoiceMuted) {
        stopCurrentAudio();
    }
    if (!mobileVoiceToggleBtn) return;
    if (isMobileVoiceMuted) {
        mobileVoiceToggleBtn.classList.add('muted');
        mobileVoiceToggleBtn.title = 'Voz en celular silenciada (toca para activar)';
        if (mobileVoiceOnIcon) mobileVoiceOnIcon.style.display = 'none';
        if (mobileVoiceOffIcon) mobileVoiceOffIcon.style.display = 'inline-block';
        if (mobileVoiceLabel) mobileVoiceLabel.innerText = 'Voz Cel: Mudo';
    } else {
        mobileVoiceToggleBtn.classList.remove('muted');
        mobileVoiceToggleBtn.title = 'Silenciar voz en el celular';
        if (mobileVoiceOnIcon) mobileVoiceOnIcon.style.display = 'inline-block';
        if (mobileVoiceOffIcon) mobileVoiceOffIcon.style.display = 'none';
        if (mobileVoiceLabel) mobileVoiceLabel.innerText = 'Voz Cel: ON';
    }
}
updateMobileVoiceUI(isMobileVoiceMuted);

if (mobileVoiceToggleBtn) {
    mobileVoiceToggleBtn.addEventListener('click', async () => {
        if (navigator.vibrate) navigator.vibrate(40);
        const nextMuted = !isMobileVoiceMuted;
        updateMobileVoiceUI(nextMuted);
        showWhatsAppToast(
            nextMuted ? 'Voz del celular desactivada' : 'Voz del celular activada',
            nextMuted ? 'No te hablaré en voz alta cuando lleguen mensajes.' : 'Volveré a leerte las respuestas por voz.'
        );
        try {
            await fetch('/api/toggle_mobile_voice', {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({ muted: nextMuted })
            });
        } catch (e) {}
    });
}

// =========================================================================
// ESCUCHA MANOS LIBRES EN CELULAR: "HOLA TARS" (WAKE WORD MOVIL)
// =========================================================================
const wakeWordToggleBtn = document.getElementById('wake-word-toggle-btn');
const wakeWordBtnLabel = document.getElementById('wake-word-btn-label');
let isWakeWordActive = localStorage.getItem('tars_wake_word_active') === 'true';

const SpeechRecognitionClass = window.SpeechRecognition || window.webkitSpeechRecognition;
let wakeRecognizer = null;
let wakeRestartTimer = null;
let isRecognizingWakeWord = false;

function hasSpeechRecognitionSupport() {
    if (window.AndroidBridge && typeof window.AndroidBridge.isSpeechAvailable === 'function') {
        return window.AndroidBridge.isSpeechAvailable();
    }
    return Boolean(SpeechRecognitionClass);
}

function playWakeWordChime() {
    try {
        const AudioContextClass = window.AudioContext || window.webkitAudioContext;
        if (!AudioContextClass) return;
        const ctx = new AudioContextClass();
        const osc = ctx.createOscillator();
        const gain = ctx.createGain();
        osc.type = 'sine';
        osc.frequency.setValueAtTime(587.33, ctx.currentTime);
        osc.frequency.exponentialRampToValueAtTime(880.0, ctx.currentTime + 0.12);
        gain.gain.setValueAtTime(0.25, ctx.currentTime);
        gain.gain.exponentialRampToValueAtTime(0.01, ctx.currentTime + 0.25);
        osc.connect(gain);
        gain.connect(ctx.destination);
        osc.onended = () => {
            try { ctx.close(); } catch (e) {}
        };
        osc.start();
        osc.stop(ctx.currentTime + 0.25);
    } catch (e) {
        console.log('[TARS WakeWord] Error generando tono:', e);
    }
}

function updateWakeWordUI(active) {
    isWakeWordActive = Boolean(active);
    localStorage.setItem('tars_wake_word_active', isWakeWordActive ? 'true' : 'false');
    if (!wakeWordToggleBtn) return;
    if (isWakeWordActive) {
        wakeWordToggleBtn.classList.add('active-wake-word');
        wakeWordToggleBtn.title = 'Escucha Hola TARS activa en celular - Toca para apagar';
        if (wakeWordBtnLabel) wakeWordBtnLabel.innerText = 'Hola TARS: ON';
        if (!isRecording && micStatusLabel) {
            micStatusLabel.innerText = 'Di "Hola TARS" o toca para hablar';
        }
    } else {
        wakeWordToggleBtn.classList.remove('active-wake-word');
        wakeWordToggleBtn.title = 'Activar escucha manos libres Hola TARS en el celular';
        if (wakeWordBtnLabel) wakeWordBtnLabel.innerText = 'Hola TARS: OFF';
        if (!isRecording && micStatusLabel) {
            micStatusLabel.innerText = 'Toca para hablar';
        }
    }
}

function startWakeWordListening() {
    if (!isWakeWordActive || isRecording) return;

    // 1. AndroidBridge nativo dentro de la App APK
    if (window.AndroidBridge && typeof window.AndroidBridge.startWakeWord === 'function') {
        window.AndroidBridge.startWakeWord();
        isRecognizingWakeWord = true;
        return;
    }

    // 2. Web Speech API (Navegadores Chrome)
    if (!SpeechRecognitionClass) return;
    if (isRecognizingWakeWord) return;

    try {
        if (!wakeRecognizer) {
            wakeRecognizer = new SpeechRecognitionClass();
            wakeRecognizer.continuous = true;
            wakeRecognizer.interimResults = true;
            wakeRecognizer.lang = 'es-AR';
            wakeRecognizer.maxAlternatives = 1;

            wakeRecognizer.onresult = (event) => {
                if (!isWakeWordActive || isRecording) return;
                for (let i = event.resultIndex; i < event.results.length; ++i) {
                    const res = event.results[i];
                    const transcript = res[0].transcript.trim().toLowerCase();

                    // Detectar "hola tars" o variantes comunes ("hola tax", "hola tar", "tars", "che tars", "oye tars")
                    const match = transcript.match(/\b(?:hola\s+|che\s+|oye\s+|ey\s+)?(?:tars|tax|tar|tor|star|task)\b(.*)/i);
                    if (match) {
                        window.onNativeWakeWordDetected((match[1] || '').trim());
                        break;
                    }
                }
            };

            wakeRecognizer.onerror = (event) => {
                isRecognizingWakeWord = false;
                if (event.error !== 'aborted' && event.error !== 'not-allowed') {
                    scheduleWakeWordRestart(1200);
                }
            };

            wakeRecognizer.onend = () => {
                isRecognizingWakeWord = false;
                if (isWakeWordActive && !isRecording) {
                    scheduleWakeWordRestart(500);
                }
            };
        }

        wakeRecognizer.start();
        isRecognizingWakeWord = true;
    } catch (e) {
        isRecognizingWakeWord = false;
        scheduleWakeWordRestart(2000);
    }
}

function stopWakeWordListening() {
    if (wakeRestartTimer) {
        clearTimeout(wakeRestartTimer);
        wakeRestartTimer = null;
    }
    if (window.AndroidBridge && typeof window.AndroidBridge.stopWakeWord === 'function') {
        try {
            window.AndroidBridge.stopWakeWord();
        } catch (e) {}
    }
    if (wakeRecognizer && isRecognizingWakeWord) {
        try {
            wakeRecognizer.stop();
        } catch (e) {}
    }
    isRecognizingWakeWord = false;
}

function scheduleWakeWordRestart(delayMs) {
    if (wakeRestartTimer) clearTimeout(wakeRestartTimer);
    if (!isWakeWordActive || isRecording) return;
    wakeRestartTimer = setTimeout(() => {
        startWakeWordListening();
    }, delayMs || 600);
}

// Callback universal para deteccion de palabra clave (App nativa o Web Speech)
window.onNativeWakeWordDetected = function(command) {
    if (!isWakeWordActive || isRecording) return;
    console.log('[TARS WakeWord] Trigger detectado:', command);
    if (navigator.vibrate) navigator.vibrate([60, 50, 100]);
    playWakeWordChime();

    stopWakeWordListening();

    if (command && command.length > 2) {
        if (micStatusLabel) micStatusLabel.innerText = 'Comando: ' + command;
        sendTextMessage(command);
    } else {
        if (micStatusLabel) micStatusLabel.innerText = 'Hola TARS detectado - Grabando...';
        startRecording();
    }
};

updateWakeWordUI(isWakeWordActive);

if (wakeWordToggleBtn) {
    wakeWordToggleBtn.addEventListener('click', () => {
        if (!hasSpeechRecognitionSupport()) {
            showWhatsAppToast('Hola TARS no disponible', 'Este navegador no tiene soporte de reconocimiento de voz. Usa la App de TARS o el botón de micrófono.');
            return;
        }
        if (navigator.vibrate) navigator.vibrate(40);
        const nextState = !isWakeWordActive;
        updateWakeWordUI(nextState);
        if (nextState) {
            startWakeWordListening();
            showWhatsAppToast('Escucha manos libres activa', 'Di "Hola TARS" en cualquier momento para hablar.');
        } else {
            stopWakeWordListening();
            showWhatsAppToast('Escucha manos libres apagada', 'Usa el botón de micrófono para hablar.');
        }
    });
}

if (isWakeWordActive) {
    const startWakeOnTouch = () => {
        startWakeWordListening();
        window.removeEventListener('click', startWakeOnTouch);
        window.removeEventListener('touchstart', startWakeOnTouch);
    };
    window.addEventListener('click', startWakeOnTouch, { once: true });
    window.addEventListener('touchstart', startWakeOnTouch, { once: true });
}

if ('serviceWorker' in navigator) {
    window.addEventListener('load', () => {
        navigator.serviceWorker.register('/sw.js').then((reg) => {
            console.log('[TARS PWA] Service Worker registrado:', reg.scope);
        }).catch((err) => {
            console.warn('[TARS PWA] Error registrando SW:', err);
        });
    });

    navigator.serviceWorker.addEventListener('message', (event) => {
        if (event.data && event.data.type === 'SET_MOBILE_VOICE_MUTE') {
            updateMobileVoiceUI(Boolean(event.data.muted));
        }
    });
}

// Manejador de instalacion de PWA en celular
let deferredInstallPrompt = null;
const pwaInstallBtn = document.getElementById('pwa-install-btn');

// Si ya esta corriendo dentro de la app instalada (modo standalone), ocultamos el boton
const isRunningStandalone = window.matchMedia('(display-mode: standalone)').matches ||
                            window.navigator.standalone === true ||
                            document.referrer.includes('android-app://');

if (pwaInstallBtn && isRunningStandalone) {
    pwaInstallBtn.style.display = 'none';
}

window.addEventListener('beforeinstallprompt', (e) => {
    e.preventDefault();
    deferredInstallPrompt = e;
    if (pwaInstallBtn && !isRunningStandalone) {
        pwaInstallBtn.style.display = 'inline-flex';
    }
});

if (pwaInstallBtn) {
    pwaInstallBtn.addEventListener('click', async () => {
        if (deferredInstallPrompt) {
            try {
                deferredInstallPrompt.prompt();
                const choiceResult = await deferredInstallPrompt.userChoice;
                if (choiceResult && choiceResult.outcome === 'accepted') {
                    pwaInstallBtn.style.display = 'none';
                }
            } catch (err) {
                console.warn('[PWA Install Error]', err);
            }
            deferredInstallPrompt = null;
        } else {
            const isIOS = /iPad|iPhone|iPod/.test(navigator.userAgent) && !window.MSStream;
            if (isIOS) {
                alert('Para instalar TARS en iPhone / iPad:\n\n1. Tocá el botón "Compartir" de Safari (cuadrado con flecha hacia arriba).\n2. Elegí "Agregar a la pantalla de inicio".');
                return;
            }

            try {
                const res = await fetch('/api/tunnel_url');
                const tdata = await res.json();
                if (tdata.tunnel_url && !window.location.origin.includes('trycloudflare.com')) {
                    if (confirm('Google Chrome en Android bloquea compilar Apps desde IPs privadas con certificado local.\n\n¿Querés abrir TARS con el enlace seguro de Cloudflare para instalar la App directamente en 1 clic?')) {
                        window.location.href = tdata.tunnel_url;
                        return;
                    }
                }
            } catch (err) {}

            alert('Para instalar TARS en tu celular:\n\nOpción 1 (Chrome): Tocá los 3 puntitos > "Agregar a la pantalla principal".\n\nOpción 2 (Samsung): Abrí esta página en el navegador "Samsung Internet" y tocalo desde la barra para instalarlo.');
        }
    });
}

window.addEventListener('appinstalled', () => {
    if (pwaInstallBtn) pwaInstallBtn.style.display = 'none';
    deferredInstallPrompt = null;
});

if ('mediaSession' in navigator) {
    try {
        navigator.mediaSession.setActionHandler('pause', () => {
            stopCurrentAudio();
        });
        navigator.mediaSession.setActionHandler('stop', () => {
            stopCurrentAudio();
        });
    } catch (e) {}
}

// Control de Mute Sonido en PC
const pcSoundToggleBtn = document.getElementById('pc-sound-toggle-btn');
const pcSoundOnIcon = document.getElementById('pc-sound-on-icon');
const pcSoundOffIcon = document.getElementById('pc-sound-off-icon');
let isPcSoundMuted = false;

function updatePcSoundUI(muted) {
    isPcSoundMuted = !!muted;
    if (!pcSoundToggleBtn) return;
    const lbl = pcSoundToggleBtn.querySelector('.pc-sound-label');
    if (isPcSoundMuted) {
        pcSoundToggleBtn.classList.add('muted');
        pcSoundToggleBtn.title = 'Audio en PC silenciado (toca para activar)';
        if (pcSoundOnIcon) pcSoundOnIcon.style.display = 'none';
        if (pcSoundOffIcon) pcSoundOffIcon.style.display = 'inline-block';
        if (lbl) lbl.innerText = 'Audio PC: Mudo';
    } else {
        pcSoundToggleBtn.classList.remove('muted');
        pcSoundToggleBtn.title = 'Silenciar audio en PC';
        if (pcSoundOnIcon) pcSoundOnIcon.style.display = 'inline-block';
        if (pcSoundOffIcon) pcSoundOffIcon.style.display = 'none';
        if (lbl) lbl.innerText = 'Audio PC: ON';
    }
}

if (pcSoundToggleBtn) {
    pcSoundToggleBtn.addEventListener('click', async () => {
        try {
            const resp = await fetch('/api/toggle_pc_sound', { method: 'POST' });
            const data = await resp.json();
            if (data && data.success) {
                updatePcSoundUI(data.pc_audio_muted);
            }
        } catch (e) {
            console.error('Error al conmutar sonido en PC:', e);
        }
    });
}

// =========================================================================
// MODO DE ESCUCHA PC (VERDE / AMARILLO / ROJO)
// =========================================================================
const pcModeBtn = document.getElementById('pc-mode-btn');
const pcModeIndicator = document.getElementById('pc-mode-indicator');
const pcModeLabel = document.getElementById('pc-mode-label');
let currentTarsMode = 'auto';

function updatePcModeUI(mode) {
    currentTarsMode = mode || 'auto';
    if (!pcModeBtn || !pcModeLabel || !pcModeIndicator) return;

    pcModeBtn.classList.remove('mode-auto', 'mode-button', 'mode-off');
    pcModeIndicator.classList.remove('online', 'warning', 'offline');

    if (currentTarsMode === 'auto') {
        pcModeBtn.classList.add('mode-auto');
        pcModeIndicator.classList.add('online');
        pcModeLabel.textContent = 'PC: AUTO';
        pcModeBtn.title = 'Modo Verde: Escucha Automatica (Hola TARS). Toca para cambiar.';
    } else if (currentTarsMode === 'button') {
        pcModeBtn.classList.add('mode-button');
        pcModeIndicator.classList.add('warning');
        pcModeLabel.textContent = 'PC: BOTON';
        pcModeBtn.title = 'Modo Amarillo: Solo Tecla F12 / PTT. Toca para cambiar.';
    } else {
        pcModeBtn.classList.add('mode-off');
        pcModeIndicator.classList.add('offline');
        pcModeLabel.textContent = 'PC: MUTE';
        pcModeBtn.title = 'Modo Rojo: Silencio Total. Toca para cambiar.';
    }
}

async function cycleTarsMode() {
    const nextMode = currentTarsMode === 'auto' ? 'button' : (currentTarsMode === 'button' ? 'off' : 'auto');
    updatePcModeUI(nextMode);
    try {
        const resp = await fetch('/api/mode', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ mode: nextMode })
        });
        const data = await resp.json();
        if (data && data.success && data.mode) {
            updatePcModeUI(data.mode);
        }
    } catch (e) {
        console.error('Error al cambiar modo de TARS:', e);
    }
}

if (pcModeBtn) {
    pcModeBtn.addEventListener('click', cycleTarsMode);
}

// =========================================================================
// GUIA RAPIDA E INSTRUCCIONES
// =========================================================================
const guideBtn = document.getElementById('guide-btn');
const guideModal = document.getElementById('guide-modal');
const guideModalOverlay = document.getElementById('guide-modal-overlay');
const guideModalClose = document.getElementById('guide-modal-close');

function showGuideModal() {
    if (guideModal) guideModal.classList.remove('hidden');
}

function hideGuideModal() {
    if (guideModal) guideModal.classList.add('hidden');
}

if (guideBtn) guideBtn.addEventListener('click', showGuideModal);
if (guideModalClose) guideModalClose.addEventListener('click', hideGuideModal);
if (guideModalOverlay) guideModalOverlay.addEventListener('click', hideGuideModal);

try {
    if (!localStorage.getItem('tars_guide_seen_v1')) {
        setTimeout(showGuideModal, 800);
        localStorage.setItem('tars_guide_seen_v1', 'true');
    }
} catch (e) {}

// =========================================================================
// SELECTOR DE RED: RED LOCAL WIFI VS TAILSCALE
// =========================================================================
const localModeToggleBtn = document.getElementById('local-mode-toggle-btn');
const localModeBtnLabel = document.getElementById('local-mode-btn-label');
const localModeModal = document.getElementById('local-mode-modal');
const localModeModalOverlay = document.getElementById('local-mode-modal-overlay');
const localModeModalClose = document.getElementById('local-mode-modal-close');
const chooseLocalModeCard = document.getElementById('choose-local-mode-card');
const chooseRemoteModeCard = document.getElementById('choose-remote-mode-card');
const badgeLocalActive = document.getElementById('badge-local-active');
const badgeRemoteActive = document.getElementById('badge-remote-active');
const localModeCardDesc = document.getElementById('local-mode-card-desc');
const remoteModeCardDesc = document.getElementById('remote-mode-card-desc');
const localModeDirectLinkContainer = document.getElementById('local-mode-direct-link-container');
const localModeDirectLink = document.getElementById('local-mode-direct-link');
const localModeNoticeText = document.getElementById('local-mode-notice-text');

let serverLocalIp = '';
let serverTailscaleIp = '';
let serverLocalUrl = '';
let serverTailscaleUrl = '';
let serverQrLocal = '';
let serverQrTailscale = '';

function isConnectedViaLocalNetwork() {
    const host = window.location.hostname.toLowerCase();
    if (host === 'localhost' || host === '127.0.0.1' || host.endsWith('.local')) {
        return true;
    }
    if (/^192\.168\./.test(host) || /^10\./.test(host) || /^172\.(1[6-9]|2\d|3[01])\./.test(host)) {
        return true;
    }
    return false;
}

function updateConnectionModeUI() {
    const isLocal = isConnectedViaLocalNetwork();

    if (localModeBtnLabel) {
        localModeBtnLabel.innerText = isLocal ? 'Red: LOCAL' : 'Red: TAILSCALE';
    }

    if (localModeToggleBtn) {
        if (isLocal) {
            localModeToggleBtn.classList.remove('remote-active');
            localModeToggleBtn.classList.add('local-active');
            localModeToggleBtn.title = 'Conectado por Red Local WiFi (sin Tailscale)';
        } else {
            localModeToggleBtn.classList.remove('local-active');
            localModeToggleBtn.classList.add('remote-active');
            localModeToggleBtn.title = 'Conectado por Tailscale (toca para cambiar a Red Local)';
        }
    }

    if (chooseLocalModeCard && chooseRemoteModeCard) {
        if (isLocal) {
            chooseLocalModeCard.classList.add('active');
            chooseRemoteModeCard.classList.remove('active', 'remote-selected');
        } else {
            chooseLocalModeCard.classList.remove('active');
            chooseRemoteModeCard.classList.add('active', 'remote-selected');
        }
    }
}

function openLocalModeModal() {
    if (!localModeModal) return;
    localModeModal.classList.remove('hidden');
    updateConnectionModeUI();

    const isLocal = isConnectedViaLocalNetwork();
    if (localModeCardDesc && serverLocalIp) {
        localModeCardDesc.innerText = `IP: ${serverLocalIp} • Conexión directa WiFi de tu casa`;
    }
    if (remoteModeCardDesc && (serverTailscaleIp || serverTailscaleUrl)) {
        remoteModeCardDesc.innerText = `${serverTailscaleUrl ? serverTailscaleUrl.replace('https://', '') : serverTailscaleIp} • Acceso seguro remoto`;
    }

    // Actualizar vista del codigo QR segun la conexion activa
    const qrImg = document.getElementById('connection-qr-img');
    const qrLoading = document.getElementById('qr-loading-label');
    const qrCaption = document.getElementById('qr-url-caption');
    const activeQr = isLocal ? serverQrLocal : (serverQrTailscale || serverQrLocal);
    const activeTargetUrl = isLocal ? serverLocalUrl : (serverTailscaleUrl || serverLocalUrl);

    if (qrImg && qrLoading) {
        if (activeQr) {
            qrImg.src = activeQr;
            qrImg.style.display = 'block';
            qrLoading.style.display = 'none';
            if (qrCaption) qrCaption.innerText = activeTargetUrl;
        } else {
            qrImg.style.display = 'none';
            qrLoading.style.display = 'block';
            qrLoading.innerText = isLocal ? 'QR para Red Local' : 'QR para Tailscale';
            if (qrCaption) qrCaption.innerText = activeTargetUrl;
        }
    }

    if (localModeDirectLinkContainer && localModeDirectLink) {
        if (!isLocal && serverLocalUrl) {
            localModeDirectLinkContainer.classList.remove('hidden');
            localModeDirectLink.href = serverLocalUrl;
            localModeDirectLink.innerText = `Conectar directo a IP Local (${serverLocalIp})`;
            if (localModeNoticeText) {
                localModeNoticeText.innerText = 'Estás en Tailscale. Para usar WiFi de tu casa sin Tailscale:';
            }
        } else {
            localModeDirectLinkContainer.classList.add('hidden');
        }
    }
}

function closeLocalModeModal() {
    if (!localModeModal) return;
    localModeModal.classList.add('hidden');
}

function switchToLocalNetwork() {
    closeLocalModeModal();
    if (isConnectedViaLocalNetwork()) {
        showWhatsAppToast(
            'Red Local activa',
            'Ya estás conectado directamente a la red WiFi de tu casa sin usar Tailscale.'
        );
        return;
    }
    if (serverLocalUrl) {
        showWhatsAppToast(
            'Cambiando a Red Local...',
            `Redirigiendo a ${serverLocalUrl} sin Tailscale`
        );
        setTimeout(() => {
            window.location.href = serverLocalUrl;
        }, 300);
    } else {
        const inputIp = prompt('Ingresa la IP local de tu PC en tu red WiFi:');
        if (inputIp && inputIp.trim()) {
            const cleanIp = inputIp.trim();
            const newUrl = `https://${cleanIp}:${window.location.port || '8443'}`;
            serverLocalIp = cleanIp;
            serverLocalUrl = newUrl;
            if (/^https:\/\/[a-zA-Z0-9.-]+(?::\d+)?$/.test(newUrl)) {
                localStorage.setItem('tars_local_ip', cleanIp);
                localStorage.setItem('tars_local_url', newUrl);
            }
            window.location.href = newUrl;
        } else {
            showWhatsAppToast(
                'IP Local no configurada',
                'No se pudo determinar la IP local para la redirección.'
            );
        }
    }
}

function switchToTailscale() {
    closeLocalModeModal();
    if (!isConnectedViaLocalNetwork()) {
        showWhatsAppToast(
            'Tailscale activo',
            'Ya estás conectado mediante la red segura de Tailscale.'
        );
        return;
    }
    if (serverTailscaleUrl) {
        showWhatsAppToast(
            'Cambiando a Tailscale...',
            `Redirigiendo a ${serverTailscaleUrl}`
        );
        setTimeout(() => {
            window.location.href = serverTailscaleUrl;
        }, 300);
    } else {
        showWhatsAppToast(
            'Tailscale no disponible',
            'No se detectó dirección de Tailscale en el servidor.'
        );
    }
}

async function loadInitialConnectionMode() {
    const cfg = window.TARS_CONNECTION_CONFIG || {};
    serverLocalIp = localStorage.getItem('tars_local_ip') || cfg.local_ip || (isConnectedViaLocalNetwork() ? window.location.hostname : '');
    serverTailscaleUrl = localStorage.getItem('tars_tailscale_url') || cfg.tailscale_url || (!isConnectedViaLocalNetwork() ? window.location.origin : '');
    serverLocalUrl = localStorage.getItem('tars_local_url') || cfg.local_url || (isConnectedViaLocalNetwork() ? window.location.origin : (serverLocalIp ? `https://${serverLocalIp}:${window.location.port || '8443'}` : ''));

    if (cfg.local_ip && !localStorage.getItem('tars_local_ip')) localStorage.setItem('tars_local_ip', cfg.local_ip);
    if (cfg.local_url && !localStorage.getItem('tars_local_url')) localStorage.setItem('tars_local_url', cfg.local_url);
    if (cfg.tailscale_url && !localStorage.getItem('tars_tailscale_url')) localStorage.setItem('tars_tailscale_url', cfg.tailscale_url);

    updateConnectionModeUI();

    try {
        const controller = new AbortController();
        const timeoutId = setTimeout(() => controller.abort(), 2500);
        const resp = await fetch('/api/connection_mode', { signal: controller.signal });
        clearTimeout(timeoutId);
        const data = await resp.json();
        if (data && data.success) {
            serverLocalIp = data.local_ip || serverLocalIp;
            serverTailscaleIp = data.tailscale_ip || '';
            serverLocalUrl = data.local_url || (serverLocalIp ? `https://${serverLocalIp}:8443` : serverLocalUrl);
            serverTailscaleUrl = data.tailscale_url || serverTailscaleUrl;
            if (serverLocalIp) localStorage.setItem('tars_local_ip', serverLocalIp);
            if (serverLocalUrl) localStorage.setItem('tars_local_url', serverLocalUrl);
            if (serverTailscaleUrl) localStorage.setItem('tars_tailscale_url', serverTailscaleUrl);
            serverQrLocal = data.qr_local || '';
            serverQrTailscale = data.qr_tailscale || '';
            updateConnectionModeUI();
        }
    } catch (e) {
        console.log('[TARS] Sin respuesta inicial del servidor, sugiriendo selector:', e);
        // Si no pudo conectar con el servidor actual al iniciar, abrir directamente la pregunta
        setTimeout(() => {
            if (!currentSyncIndex && !activeChatId) {
                openLocalModeModal();
            }
        }, 600);
    }
}

if (localModeToggleBtn) {
    localModeToggleBtn.addEventListener('click', openLocalModeModal);
}
if (localModeModalClose) {
    localModeModalClose.addEventListener('click', closeLocalModeModal);
}
if (localModeModalOverlay) {
    localModeModalOverlay.addEventListener('click', closeLocalModeModal);
}
if (chooseLocalModeCard) {
    chooseLocalModeCard.addEventListener('click', switchToLocalNetwork);
    chooseLocalModeCard.addEventListener('keydown', (e) => {
        if (e.key === 'Enter' || e.key === ' ') {
            e.preventDefault();
            switchToLocalNetwork();
        }
    });
}
if (chooseRemoteModeCard) {
    chooseRemoteModeCard.addEventListener('click', switchToTailscale);
    chooseRemoteModeCard.addEventListener('keydown', (e) => {
        if (e.key === 'Enter' || e.key === ' ') {
            e.preventDefault();
            switchToTailscale();
        }
    });
}
if (localModeDirectLink) {
    localModeDirectLink.addEventListener('click', (e) => {
        e.preventDefault();
        switchToLocalNetwork();
    });
}

// Selector de Chats de Antigravity
const chatSelectorBtn = document.getElementById('chat-selector-btn');
const currentChatTitle = document.getElementById('current-chat-title');
const chatsModal = document.getElementById('chats-modal');
const chatsModalOverlay = document.getElementById('chats-modal-overlay');
const chatsModalClose = document.getElementById('chats-modal-close');
const chatsList = document.getElementById('chats-list');
const prevChatBtn = document.getElementById('prev-chat-btn');
const nextChatBtn = document.getElementById('next-chat-btn');
let activeChatId = '';

function openChatsModal() {
    if (!chatsModal) return;
    chatsModal.classList.remove('hidden');
    loadChatsList();
}

function closeChatsModal() {
    if (!chatsModal) return;
    chatsModal.classList.add('hidden');
}

let currentChatsTab = 'antigravity';

function updateChatsTabsUI() {
    const tabAgy = document.getElementById('chats-tab-agy');
    const tabOpen = document.getElementById('chats-tab-open');
    if (!tabAgy || !tabOpen) return;
    tabAgy.classList.toggle('active', currentChatsTab !== 'opencode');
    tabOpen.classList.toggle('active', currentChatsTab === 'opencode');
}

const chatsSearchInput = document.getElementById('chats-search-input');
const newChatBtn = document.getElementById('new-chat-btn');
let cachedChatsData = null;

function isExtraOpenCodeEnabled() {
    try {
        return localStorage.getItem('tars_extra_opencode_enabled') === '1';
    } catch (e) {
        return false;
    }
}

function renderChatsFromData(data) {
    if (!chatsList || !data) return;
    let chats = Array.isArray(data.chats) ? [...data.chats] : [];

    const existeActivo = activeChatId && chats.some(c => c.id === activeChatId);
    if (data.current_id && !existeActivo) {
        activeChatId = data.current_id;
    }

    if (data.active_pc && typeof updateActivePcUI === 'function') {
        updateActivePcUI(data.active_pc);
    }

    if (isExtraOpenCodeEnabled() && currentChatsTab === 'opencode') {
        chats = chats.filter(c => c.cerebro === 'opencode');
    } else {
        chats = chats.filter(c => c.cerebro !== 'opencode');
    }

    const q = (chatsSearchInput && chatsSearchInput.value ? chatsSearchInput.value : '').trim().toLowerCase();
    if (q) {
        chats = chats.filter(c =>
            String(c.title || '').toLowerCase().includes(q) ||
            String(c.project || '').toLowerCase().includes(q)
        );
    }

    updateChatsTabsUI();

    if (chats.length === 0) {
        const msg = q
            ? `Sin resultados para "${q}"`
            : ((isExtraOpenCodeEnabled() && currentChatsTab === 'opencode')
                ? 'Sin chats en OpenCode todavia'
                : (data.error || 'No se detectaron chats abiertos'));
        chatsList.innerHTML = `<div class="empty-chats">${escapeHtml(String(msg || ""))}</div>`;
        return;
    }

    chats.sort((a, b) => {
        const pinDiff = (b.pinned ? 1 : 0) - (a.pinned ? 1 : 0);
        if (pinDiff !== 0) return pinDiff;
        const ordA = typeof a.sidebar_order === 'number' ? a.sidebar_order : 9999;
        const ordB = typeof b.sidebar_order === 'number' ? b.sidebar_order : 9999;
        return ordA - ordB;
    });

    chatsList.innerHTML = '';

    const createChatItem = (chat) => {
        const item = document.createElement('div');
        const isOffline = chat.pc_online === false;
        item.className = `chat-item ${(chat.id === activeChatId && chat.active) ? 'active' : ''} ${isOffline ? 'chat-item-offline' : ''}`;

        const pcBadgeClass = chat.is_local ? 'local' : (isOffline ? 'offline' : 'remote');
        const pcName = chat.cerebro === 'opencode' ? 'OpenCode' : (chat.pc_name || (chat.is_local ? 'Local' : 'Remoto'));
        const pinBadge = chat.pinned ? '<span class="chat-pin-badge">Fijado</span>' : '';
        const ageBadge = chat.age_label ? `<span class="chat-age-badge">${escapeHtml(String(chat.age_label))}</span>` : '';
        const loadingDot = chat.is_loading ? '<span class="chat-loading-dot" title="Respondiendo"></span>' : '';
        const statusTag = isOffline ? '<span class="chat-offline-tag">Offline</span>' : '';
        const activeBadge = chat.active ? '<span class="chat-item-badge">Activo</span>' : '';

        item.innerHTML = `
            <div class="chat-item-header">
                <span class="chat-item-title">${loadingDot}${escapeHtml(String(chat.title || ""))}</span>
                <div class="chat-item-meta">
                    ${ageBadge}
                    ${pinBadge}
                    <span class="chat-pc-badge ${pcBadgeClass}">${escapeHtml(String(pcName || ""))}</span>
                    ${statusTag}
                    ${activeBadge}
                </div>
            </div>
        `;

        if (chat.active && currentChatTitle) {
            currentChatTitle.innerText = chat.title;
        }

        item.addEventListener('click', () => {
            switchAntigravityChat(chat.id, chat.pc_id);
        });
        return item;
    };

    if (isExtraOpenCodeEnabled() && currentChatsTab === 'opencode') {
        chats.forEach(c => chatsList.appendChild(createChatItem(c)));
        return;
    }

    const pinned = chats.filter(c => c.pinned);
    const regular = chats.filter(c => !c.pinned);

    if (pinned.length > 0) {
        const hdr = document.createElement('div');
        hdr.className = 'chats-section-header';
        hdr.innerText = 'Fijados';
        chatsList.appendChild(hdr);
        pinned.forEach(c => chatsList.appendChild(createChatItem(c)));
    }

    if (regular.length > 0) {
        const hdr = document.createElement('div');
        hdr.className = 'chats-section-header';
        hdr.innerText = 'Proyectos';
        chatsList.appendChild(hdr);

        const groups = new Map();
        regular.forEach(c => {
            const proj = (c.project && String(c.project).trim()) ? String(c.project).trim() : 'General';
            if (!groups.has(proj)) groups.set(proj, []);
            groups.get(proj).push(c);
        });

        groups.forEach((groupChats, projName) => {
            const ph = document.createElement('div');
            ph.className = 'chats-project-header';
            ph.innerText = projName;
            chatsList.appendChild(ph);
            groupChats.forEach(c => chatsList.appendChild(createChatItem(c)));
        });
    }
}

async function loadChatsList() {
    if (!chatsList) return;
    if (cachedChatsData) {
        renderChatsFromData(cachedChatsData);
    } else {
        renderModalLoading(chatsList, 'Buscando chats abiertos...');
    }
    try {
        const url = isExtraOpenCodeEnabled() ? '/api/chats?include_opencode=1' : '/api/chats';
        const resp = await fetch(url);
        if (!resp.ok) throw new Error('HTTP ' + resp.status);
        const data = await resp.json();
        cachedChatsData = data;
        renderChatsFromData(data);
    } catch (err) {
        if (!cachedChatsData) {
            renderModalError(chatsList, 'Error conectando con el servidor', loadChatsList);
        }
    }
}

if (chatsSearchInput) {
    chatsSearchInput.addEventListener('input', () => {
        if (cachedChatsData) renderChatsFromData(cachedChatsData);
    });
}

if (newChatBtn) {
    newChatBtn.addEventListener('click', async () => {
        closeChatsModal();
        if (micStatusLabel) micStatusLabel.innerText = 'Creando nuevo chat...';
        try {
            const resp = await fetch('/api/antigravity/new_chat', {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({})
            });
            const res = await resp.json();
            if (res && res.success) {
                activeChatId = res.id || res.chat_id || '';
                renderedStepIndices.clear();
                currentSyncIndex = 0;
                if (chatContainer) chatContainer.innerHTML = '';
                if (currentChatTitle) currentChatTitle.innerText = res.title || 'Nueva Conversacion';
                appendMessage('assistant', 'Nuevo chat creado en Antigravity. Escribe o habla para comenzar.', null, null, false);
                showWhatsAppToast('Nuevo chat', 'Conversacion iniciada');
            } else {
                showWhatsAppToast('Antigravity', (res && res.error) ? res.error : 'No se pudo crear el chat');
            }
        } catch (e) {
            showWhatsAppToast('Error', 'No se pudo crear el nuevo chat');
        } finally {
            if (micStatusLabel) micStatusLabel.innerText = 'Toca para hablar';
        }
    });
}

function renderChatHistory(messages, lastStepIndex) {
    if (!chatContainer || !Array.isArray(messages)) return;
    chatContainer.innerHTML = '';
    renderedStepIndices.clear();

    if (messages.length === 0) {
        const title = currentChatTitle ? currentChatTitle.innerText : 'Conversacion';
        appendMessage('assistant', `Chat activo: ${title}. Puedes hablar o escribir para continuar.`, null, null, false);
        currentSyncIndex = 0;
        return;
    }

    messages.forEach(msg => {
        const isAssistant = (msg.role === 'assistant');
        appendMessage(
            isAssistant ? 'assistant' : 'user',
            msg.content,
            msg.media || null,
            null,
            false
        );
        if (msg.step_index) {
            renderedStepIndices.add(msg.step_index);
        }
    });

    if (lastStepIndex) {
        currentSyncIndex = lastStepIndex;
    }
    chatContainer.scrollTop = chatContainer.scrollHeight;
}

let isLoadingHistory = false;
async function loadChatHistory(chatId, pcId = '') {
    if (!chatId || isLoadingHistory) return;
    isLoadingHistory = true;
    try {
        let url = `/api/chat_history?chat_id=${encodeURIComponent(chatId)}&limit=10`;
        if (pcId) {
            url += `&pc_id=${encodeURIComponent(pcId)}`;
        }
        const resp = await fetch(url);
        const data = await resp.json();
        if (data && Array.isArray(data.messages)) {
            renderChatHistory(data.messages, data.last_step_index);
        }
    } catch (e) {
        console.warn('[TARS Web] Error cargando historial:', e);
    } finally {
        isLoadingHistory = false;
    }
}

async function switchAntigravityChat(target, pcId = '') {
    closeChatsModal();
    if (chatContainer) {
        chatContainer.innerHTML = `
            <div class="chat-loading-placeholder">
                <div class="loading-spinner"></div>
                <span>Cambiando chats, por favor espere...</span>
            </div>
        `;
    }
    if (micStatusLabel) {
        micStatusLabel.innerText = 'Cambiando chats, por favor espere...';
    }
    try {
        const payload = { target: target };
        if (pcId) {
            payload.pc_id = pcId;
        }
        const resp = await fetch('/api/switch_chat', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify(payload)
        });
        const res = await resp.json();
        if (res.active_pc && typeof updateActivePcUI === 'function') {
            updateActivePcUI(res.active_pc);
        }
        if (res.success) {
            if (currentChatTitle) {
                currentChatTitle.innerText = res.title;
            }
            if (res.id) {
                activeChatId = res.id;
            }

            if (Array.isArray(res.messages) && res.messages.length > 0) {
                renderChatHistory(res.messages, res.last_step_index);
            } else {
                await loadChatHistory(activeChatId, pcId);
            }

            micStatusLabel.innerText = 'Toca para hablar';
            syncWithAntigravity();
        } else if (res.offline) {
            activeChatId = target;
            await loadChatHistory(target, pcId);
            if (micStatusLabel) {
                micStatusLabel.innerText = 'PC fuera de línea (Historial en caché)';
            }
        } else {
            showWhatsAppToast('Error al cambiar de chat', res.error || 'No se pudo cambiar de chat');
            micStatusLabel.innerText = 'Toca para hablar';
        }
    } catch (err) {
        showWhatsAppToast('Error de conexion', 'No se pudo comunicar con TARS para cambiar de chat');
        micStatusLabel.innerText = 'Toca para hablar';
    }
}

async function loadInitialChatTitle() {
    try {
        const resp = await fetch('/api/chats');
        const data = await resp.json();
        if (data.active_pc && typeof updateActivePcUI === 'function') {
            updateActivePcUI(data.active_pc);
        }
        activeChatId = data.current_id || '';
        const chats = data.chats || [];
        const activeChat = chats.find(c => c.active || c.id === activeChatId);
        if (activeChat && currentChatTitle) {
            currentChatTitle.innerText = activeChat.title;
        }
        if (activeChatId) {
            const activeChatPcId = activeChat ? (activeChat.pc_id || '') : '';
            await loadChatHistory(activeChatId, activeChatPcId);
        }
    } catch (e) {
        // Silencioso
    }
}

if (chatSelectorBtn) {
    chatSelectorBtn.addEventListener('click', openChatsModal);
}
if (chatsModalClose) {
    chatsModalClose.addEventListener('click', closeChatsModal);
}
if (chatsModalOverlay) {
    chatsModalOverlay.addEventListener('click', closeChatsModal);
}

// ===== TABS DE CEREBRO EN EL MODAL DE CHATS =====
const chatsTabAgy = document.getElementById('chats-tab-agy');
const chatsTabOpen = document.getElementById('chats-tab-open');
function setChatsTab(tab) {
    currentChatsTab = (tab === 'opencode') ? 'opencode' : 'antigravity';
    try { localStorage.setItem('tars_chats_tab', currentChatsTab); } catch (e) {}
    updateChatsTabsUI();
    loadChatsList();
}
if (chatsTabAgy) chatsTabAgy.addEventListener('click', () => setChatsTab('antigravity'));
if (chatsTabOpen) chatsTabOpen.addEventListener('click', () => setChatsTab('opencode'));
try {
    const tabGuardado = localStorage.getItem('tars_chats_tab');
    if (tabGuardado === 'opencode') currentChatsTab = 'opencode';
} catch (e) {}
if (prevChatBtn) {
    prevChatBtn.addEventListener('click', () => switchAntigravityChat('anterior'));
}
if (nextChatBtn) {
    nextChatBtn.addEventListener('click', () => switchAntigravityChat('siguiente'));
}

// ===== SELECTOR DE MODELOS DE IA DE ANTIGRAVITY =====
const modelSelectorBtn = document.getElementById('model-selector-btn');
const currentModelTitle = document.getElementById('current-model-title');
const modelsModal = document.getElementById('models-modal');
const modelsModalOverlay = document.getElementById('models-modal-overlay');
const modelsModalClose = document.getElementById('models-modal-close');
const modelsList = document.getElementById('models-list');

function formatShortModelName(fullName) {
    if (!fullName) return 'Modelo IA';
    return fullName
        .replace(/^Gemini\s+/i, 'G-')
        .replace(/^Claude\s+/i, '')
        .replace(/\(Thinking\)/i, '')
        .replace(/\s+/g, ' ')
        .trim();
}

function updateCurrentModelUI(modelStr) {
    if (modelStr && currentModelTitle) {
        currentModelTitle.innerText = formatShortModelName(modelStr);
        if (modelSelectorBtn) {
            modelSelectorBtn.title = `Modelo actual: ${modelStr}`;
        }
    }
}

function openModelsModal() {
    if (!modelsModal) return;
    modelsModal.classList.remove('hidden');
    loadModelsList();
}

function closeModelsModal() {
    if (!modelsModal) return;
    modelsModal.classList.add('hidden');
}

async function loadModelsList() {
    if (!modelsList) return;
    renderModalLoading(modelsList, 'Consultando modelos disponibles...');
    try {
        const [respCerebro, resp] = await Promise.all([
            fetch('/api/cerebro').catch(() => null),
            fetch('/api/models')
        ]);
        if (!resp.ok) throw new Error('HTTP ' + resp.status);
        if (respCerebro && respCerebro.ok) {
            const dc = await respCerebro.json().catch(() => null);
            if (dc) updateBrainUI(dc.cerebro || currentCerebro, dc.disponible || {});
        }
        const data = await resp.json();
        const models = data.models || [];
        if (data.current_model) {
            updateCurrentModelUI(data.current_model);
        }
        if (data.current_model && currentModelTitle) {
            currentModelTitle.innerText = formatShortModelName(data.current_model);
        }
        if (models.length === 0) {
            modelsList.innerHTML = '<div class="empty-chats">No se pudieron leer los modelos</div>';
            return;
        }
        modelsList.innerHTML = '';
        models.forEach(m => {
            if (m.is_orchestrator && Array.isArray(m.sub_models)) {
                const group = document.createElement('div');
                group.className = 'model-orchestrator-group';
                const hdr = document.createElement('div');
                hdr.className = 'chats-section-header';
                hdr.innerText = m.name || 'Orchestrator';
                group.appendChild(hdr);
                m.sub_models.forEach(sub => {
                    const subCard = document.createElement('div');
                    subCard.className = `model-item model-sub-item ${sub.active ? 'active' : ''}`;
                    const badge = sub.active ? '<span class="chat-item-badge">En uso</span>' : '';
                    const subDisplay = sub.label || (sub.effort ? `${sub.name} (${sub.effort})` : sub.name);
                    subCard.innerHTML = `
                        <div class="model-item-top">
                            <span class="model-item-name">${escapeHtml(String(subDisplay || ""))}</span>
                            ${badge}
                        </div>
                    `;
                    subCard.addEventListener('click', () => {
                        switchAntigravityModel(sub.label || sub.name, sub.effort || null, { is_orchestrator: true });
                    });
                    group.appendChild(subCard);
                });
                modelsList.appendChild(group);
                return;
            }

            const card = document.createElement('div');
            card.className = `model-item ${m.active ? 'active' : ''}`;

            const top = document.createElement('div');
            top.className = 'model-item-top';
            let statusBadge = m.active
                ? '<span class="chat-item-badge">En uso</span>'
                : (m.effort ? `<span style="font-size:0.75rem;color:var(--text-muted);">${escapeHtml(String(m.effort))}</span>` : '');
            top.innerHTML = `
                <span class="model-item-name">${escapeHtml(String(m.name || ""))}</span>
                ${statusBadge}
            `;
            card.appendChild(top);

            const variantes = Array.isArray(m.variants) ? m.variants.map(v => String(v)) : [];
            if (variantes.length > 0) {
                const pills = document.createElement('div');
                pills.className = 'effort-pills';
                const titulosVariante = {
                    low: 'Rapido (Low)', medium: 'Medio (Med)',
                    high: 'Maximo (High)', default: 'Equilibrado (Default)'
                };
                variantes.forEach(v => {
                    const vLower = v.toLowerCase();
                    const pill = document.createElement('button');
                    pill.className = `effort-pill ${(m.active && String(m.effort || '').toLowerCase() === vLower) ? 'active' : ''}`;
                    pill.innerText = titulosVariante[vLower] || v;
                    pill.addEventListener('click', (e) => {
                        e.stopPropagation();
                        switchAntigravityModel(m.name, v, m);
                    });
                    pills.appendChild(pill);
                });
                card.appendChild(pills);
            } else if (m.has_effort) {
                const pills = document.createElement('div');
                pills.className = 'effort-pills';
                ['Low', 'Medium', 'High'].forEach(eff => {
                    const pill = document.createElement('button');
                    pill.className = `effort-pill ${(m.active && (data.current_model || '').toLowerCase().includes(eff.toLowerCase())) || (!m.active && m.effort === eff) ? 'active' : ''}`;
                    pill.innerText = eff === 'Low' ? 'Rapido (Low)' : (eff === 'Medium' ? 'Medio (Med)' : 'Maximo (High)');
                    pill.addEventListener('click', (e) => {
                        e.stopPropagation();
                        switchAntigravityModel(m.name, eff);
                    });
                    pills.appendChild(pill);
                });
                card.appendChild(pills);
            }

            card.addEventListener('click', () => {
                if (m.disabled) return;
                switchAntigravityModel(m.name, m.effort || null, m);
            });
            modelsList.appendChild(card);
        });
    } catch (e) {
        renderModalError(modelsList, 'Error conectando con el servidor', loadModelsList);
    }
}

async function switchAntigravityModel(modelName, effort = null, extra = null) {
    closeModelsModal();
    micStatusLabel.innerText = `Cambiando a ${modelName}...`;
    const cuerpo = { model: modelName, effort: effort };
    if (extra && extra.is_orchestrator) {
        cuerpo.is_orchestrator = true;
    }
    // Modelos de OpenCode viajan con id, proveedor y variant exactos
    if (extra && extra.id) {
        cuerpo.model_id = extra.id;
        if (extra.provider) cuerpo.provider = extra.provider;
        if (Array.isArray(extra.variants) && extra.variants.map(v => String(v).toLowerCase()).includes(String(effort || '').toLowerCase())) {
            cuerpo.variant = String(effort).toLowerCase();
        }
    }
    try {
        const resp = await fetch('/api/switch_model', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify(cuerpo)
        });
        const res = await resp.json();
        if (res && res.success) {
            const finalName = res.current_model || (effort ? `${modelName} ${effort}` : modelName);
            updateCurrentModelUI(finalName);
            showWhatsAppToast('Modelo IA actualizado', `Ahora estás usando: ${finalName}`);
            micStatusLabel.innerText = 'Toca para hablar';
        } else {
            showWhatsAppToast('Modelo IA', (res && res.error) ? res.error : 'No se pudo cambiar el modelo');
            micStatusLabel.innerText = 'Toca para hablar';
        }
    } catch (e) {
        showWhatsAppToast('Error', 'Error cambiando el modelo en la PC');
        micStatusLabel.innerText = 'Toca para hablar';
    }
}

if (modelSelectorBtn) {
    modelSelectorBtn.addEventListener('click', openModelsModal);
}
if (modelsModalClose) {
    modelsModalClose.addEventListener('click', closeModelsModal);
}
if (modelsModalOverlay) {
    modelsModalOverlay.addEventListener('click', closeModelsModal);
}

// ===== SELECTOR DE CEREBRO: OpenCode o Antigravity =====
let currentCerebro = 'antigravity';

// ===== MENU DE EXTRAS (Controles de PC, QR Android y OpenCode Opcional) =====
const extrasModalBtn = document.getElementById('extras-modal-btn');
const extrasModal = document.getElementById('extras-modal');
const extrasModalOverlay = document.getElementById('extras-modal-overlay');
const extrasModalClose = document.getElementById('extras-modal-close');
const androidQrScanBtn = document.getElementById('android-qr-scan-btn');
const extraOpenCodeToggle = document.getElementById('extra-opencode-toggle');

function applyOpenCodeExtraVisibility() {
    const enabled = isExtraOpenCodeEnabled();
    const chatsBrainSel = document.getElementById('chats-brain-selector');
    const modelsBrainSel = document.getElementById('brain-selector');
    if (chatsBrainSel) chatsBrainSel.classList.toggle('hidden', !enabled);
    if (modelsBrainSel) modelsBrainSel.classList.toggle('hidden', !enabled);
    if (extraOpenCodeToggle) {
        extraOpenCodeToggle.innerText = enabled ? 'Activado' : 'Desactivado';
        extraOpenCodeToggle.setAttribute('aria-pressed', enabled ? 'true' : 'false');
        extraOpenCodeToggle.classList.toggle('opencode-active', enabled);
    }
    if (!enabled) {
        currentChatsTab = 'antigravity';
        if (currentCerebro === 'opencode') {
            elegirCerebro('antigravity');
        }
    }
}

if (extrasModalBtn && extrasModal) {
    extrasModalBtn.addEventListener('click', () => extrasModal.classList.remove('hidden'));
}
if (extrasModalClose && extrasModal) {
    extrasModalClose.addEventListener('click', () => extrasModal.classList.add('hidden'));
}
if (extrasModalOverlay && extrasModal) {
    extrasModalOverlay.addEventListener('click', () => extrasModal.classList.add('hidden'));
}
if (androidQrScanBtn) {
    if (window.AndroidBridge && typeof window.AndroidBridge.openQrScanner === 'function') {
        androidQrScanBtn.classList.remove('hidden');
        androidQrScanBtn.addEventListener('click', () => {
            if (extrasModal) extrasModal.classList.add('hidden');
            try { window.AndroidBridge.openQrScanner(); } catch (e) {}
        });
    }
}
if (extraOpenCodeToggle) {
    extraOpenCodeToggle.addEventListener('click', () => {
        const nextEnabled = !isExtraOpenCodeEnabled();
        try {
            localStorage.setItem('tars_extra_opencode_enabled', nextEnabled ? '1' : '0');
        } catch (e) {}
        applyOpenCodeExtraVisibility();
        showWhatsAppToast(
            'Modo OpenCode',
            nextEnabled ? 'Integracion OpenCode habilitada en Chats y Modelos.' : 'Integracion OpenCode desactivada.'
        );
    });
}
applyOpenCodeExtraVisibility();

// ===== CONTROL DE PANTALLA FREEFALL (DRIVE / DRY-RUN) =====
const extraFreefallToggle = document.getElementById('extra-freefall-toggle');
const freefallDrivePill = document.getElementById('freefall-drive-pill');
let freefallDriveEnabled = false;

function updateFreeFallUI(enabled) {
    freefallDriveEnabled = Boolean(enabled);
    if (extraFreefallToggle) {
        extraFreefallToggle.innerText = freefallDriveEnabled ? 'Drive ON' : 'Dry-Run';
        extraFreefallToggle.setAttribute('aria-pressed', freefallDriveEnabled ? 'true' : 'false');
        extraFreefallToggle.classList.toggle('freefall-active', freefallDriveEnabled);
    }
    if (freefallDrivePill) {
        freefallDrivePill.classList.toggle('hidden', !freefallDriveEnabled);
    }
}

async function setFreeFallDrive(enabled) {
    try {
        const resp = await fetch('/api/freefall/mode', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ drive_enabled: Boolean(enabled) })
        });
        const res = await resp.json();
        if (res && res.success) {
            updateFreeFallUI(Boolean(res.drive_enabled));
            showWhatsAppToast(
                'FreeFall Pantalla',
                res.drive_enabled ? 'Modo Drive activo (doble Esc para detener)' : 'Modo seguro Dry-Run activo'
            );
        } else {
            showWhatsAppToast('FreeFall', (res && res.error) ? res.error : 'No se pudo cambiar el modo');
        }
    } catch (e) {
        showWhatsAppToast('FreeFall', 'Error comunicando con el servidor');
    }
}

async function loadFreeFallStatus() {
    try {
        const resp = await fetch('/api/freefall/status');
        const data = await resp.json();
        if (data && data.ok) {
            updateFreeFallUI(Boolean(data.drive_enabled));
        }
    } catch (e) {}
}

if (extraFreefallToggle) {
    extraFreefallToggle.addEventListener('click', () => {
        setFreeFallDrive(!freefallDriveEnabled);
    });
}
if (freefallDrivePill) {
    freefallDrivePill.addEventListener('click', () => {
        setFreeFallDrive(false);
    });
}
loadFreeFallStatus();

// ===== CONTROL DE PERMISOS / TURBO ANTIGRAVITY =====
const permissionsModeBtn = document.getElementById('permissions-mode-btn');
const currentPermissionsTitle = document.getElementById('current-permissions-title');
const permissionsModal = document.getElementById('permissions-modal');
const permissionsModalOverlay = document.getElementById('permissions-modal-overlay');
const permissionsModalClose = document.getElementById('permissions-modal-close');
const permissionsList = document.getElementById('permissions-list');

function updatePermissionsUI(presetInfo) {
    if (!currentPermissionsTitle || !presetInfo) return;
    const rawLabel = (typeof presetInfo === 'object') ? (presetInfo.current || '') : String(presetInfo || '');
    const locked = Boolean(typeof presetInfo === 'object' && presetInfo.locked);
    if (!rawLabel) return;
    const shortLabel = String(rawLabel)
        .replace(/^Auto\s*[-:]?\s*/i, '')
        .replace(/^Turbo$/i, 'Turbo');
    currentPermissionsTitle.innerText = shortLabel || 'Auto';
    if (permissionsModeBtn) {
        permissionsModeBtn.classList.toggle('turbo-active', /turbo/i.test(String(rawLabel)));
        permissionsModeBtn.disabled = locked;
        permissionsModeBtn.style.opacity = locked ? '0.6' : '';
        permissionsModeBtn.title = locked ? 'Bloqueado mientras el agente ejecuta' : 'Modo de permisos / Turbo';
    }
}

async function loadPermissionsOptions() {
    if (!permissionsList) return;
    renderModalLoading(permissionsList, 'Leyendo modos de ejecucion...');
    try {
        const resp = await fetch('/api/antigravity/permissions?options=1');
        if (!resp.ok) throw new Error('HTTP ' + resp.status);
        const data = await resp.json();
        const opts = Array.isArray(data.options) ? data.options : [];
        if (data.current) updatePermissionsUI(data);
        if (data.locked) {
            permissionsList.innerHTML = '<div class="empty-chats">No se puede cambiar el modo mientras el agente esta ejecutando</div>';
            return;
        }
        if (opts.length === 0) {
            permissionsList.innerHTML = '<div class="empty-chats">No se detectaron presets en Antigravity</div>';
            return;
        }
        permissionsList.innerHTML = '';
        opts.forEach(opt => {
            const btn = document.createElement('div');
            const isSelected = Boolean(opt.selected);
            const isDisabled = Boolean(opt.disabled);
            btn.className = `model-item ${isSelected ? 'active' : ''} ${isDisabled ? 'chat-item-offline' : ''}`;
            const badge = isSelected ? '<span class="chat-item-badge">Activo</span>' : '';
            btn.innerHTML = `
                <div class="model-item-top">
                    <span class="model-item-name">${escapeHtml(String(opt.label || ''))}</span>
                    ${badge}
                </div>
                ${opt.description ? `<div class="permission-opt-desc">${escapeHtml(String(opt.description))}</div>` : ''}
            `;
            btn.addEventListener('click', async () => {
                if (isDisabled) return;
                if (permissionsModal) permissionsModal.classList.add('hidden');
                try {
                    const r = await fetch('/api/antigravity/permissions', {
                        method: 'POST',
                        headers: { 'Content-Type': 'application/json' },
                        body: JSON.stringify({ preset: opt.id || opt.label, id: opt.id || '' })
                    });
                    const res = await r.json();
                    if (res && res.success) {
                        updatePermissionsUI(res);
                        showWhatsAppToast('Modo actualizado', res.current || opt.label);
                    } else {
                        showWhatsAppToast('Antigravity', (res && res.error) ? res.error : 'No se pudo cambiar el modo');
                    }
                } catch (e) {
                    showWhatsAppToast('Error', 'No se pudo cambiar el preset');
                }
            });
            permissionsList.appendChild(btn);
        });
    } catch (e) {
        renderModalError(permissionsList, 'Error conectando con el servidor', loadPermissionsOptions);
    }
}

if (permissionsModeBtn && permissionsModal) {
    permissionsModeBtn.addEventListener('click', () => {
        permissionsModal.classList.remove('hidden');
        loadPermissionsOptions();
    });
}
if (permissionsModalClose && permissionsModal) {
    permissionsModalClose.addEventListener('click', () => permissionsModal.classList.add('hidden'));
}
if (permissionsModalOverlay && permissionsModal) {
    permissionsModalOverlay.addEventListener('click', () => permissionsModal.classList.add('hidden'));
}

// ===== COMANDOS SLASH ANTIGRAVITY =====
const slashCmdBtn = document.getElementById('slash-cmd-btn');
const slashModal = document.getElementById('slash-modal');
const slashModalOverlay = document.getElementById('slash-modal-overlay');
const slashModalClose = document.getElementById('slash-modal-close');
const slashList = document.getElementById('slash-list');

const SLASH_COMMANDS_CATALOG = [
    { cmd: '/plan', desc: 'Activa planificacion paso a paso antes de editar', direct: false },
    { cmd: '/boost', desc: 'Modo de razonamiento profundo y verificacion rigurosa', direct: false },
    { cmd: '/grill-me', desc: 'Entrevista breve para alinear decisiones de diseno', direct: false },
    { cmd: '/teamwork', desc: 'Coordina multiples agentes en paralelo', direct: false },
    { cmd: '/compact', desc: 'Resume la conversacion para liberar contexto', direct: true },
    { cmd: '/goal', desc: 'Modo autonomo continuo hasta cumplir el objetivo', direct: false },
    { cmd: '/learn', desc: 'Guarda aprendizajes o correcciones del proyecto', direct: false }
];

function renderSlashCommandsList() {
    if (!slashList) return;
    slashList.innerHTML = '';
    SLASH_COMMANDS_CATALOG.forEach(item => {
        const card = document.createElement('div');
        card.className = 'model-item';
        card.innerHTML = `
            <div class="model-item-top">
                <span class="model-item-name">${escapeHtml(item.cmd)}</span>
                <span class="chat-pc-badge local">${item.direct ? 'Directo' : 'Insertar'}</span>
            </div>
            <div class="permission-opt-desc">${escapeHtml(item.desc)}</div>
        `;
        card.addEventListener('click', async () => {
            if (slashModal) slashModal.classList.add('hidden');
            if (item.direct) {
                try {
                    const r = await fetch('/api/antigravity/slash', {
                        method: 'POST',
                        headers: { 'Content-Type': 'application/json' },
                        body: JSON.stringify({ command: item.cmd })
                    });
                    const res = await r.json();
                    if (res && res.success) {
                        showWhatsAppToast('Comando enviado', item.cmd);
                    } else {
                        showWhatsAppToast('Antigravity', (res && res.error) ? res.error : 'No se pudo ejecutar');
                    }
                } catch (e) {
                    showWhatsAppToast('Error', 'Fallo al enviar comando');
                }
            } else if (textInput) {
                const cur = textInput.value || '';
                textInput.value = cur.startsWith(item.cmd) ? cur : `${item.cmd} ${cur}`.trimStart();
                textInput.focus();
            }
        });
        slashList.appendChild(card);
    });
}

if (slashCmdBtn && slashModal) {
    slashCmdBtn.addEventListener('click', () => {
        slashModal.classList.remove('hidden');
        renderSlashCommandsList();
    });
}
if (slashModalClose && slashModal) {
    slashModalClose.addEventListener('click', () => slashModal.classList.add('hidden'));
}
if (slashModalOverlay && slashModal) {
    slashModalOverlay.addEventListener('click', () => slashModal.classList.add('hidden'));
}

// ===== INTERACCIONES EN VIVO ANTIGRAVITY (Preguntas, Permisos, Subagentes, Planes) =====
const antigravityInteractiveSlot = document.getElementById('antigravity-interactive-slot');
let lastAgyInteractiveSignature = '';

async function sendAntigravityInteractiveReply(payload) {
    try {
        const body = Object.assign({ chat_id: activeChatId || '' }, payload || {});
        const r = await fetch('/api/antigravity/interactive/reply', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify(body)
        });
        const res = await r.json();
        if (res && res.success) {
            if (antigravityInteractiveSlot) antigravityInteractiveSlot.innerHTML = '';
            lastAgyInteractiveSignature = '';
            showWhatsAppToast('Antigravity', 'Respuesta enviada');
        } else {
            showWhatsAppToast('Antigravity', (res && res.error) ? res.error : 'No se pudo responder');
        }
    } catch (e) {
        showWhatsAppToast('Error', 'Error enviando respuesta a Antigravity');
    }
}

function renderAntigravityInteractiveCard(interactive) {
    if (!antigravityInteractiveSlot) return;
    if (!interactive || !interactive.type) {
        if (lastAgyInteractiveSignature !== '') {
            antigravityInteractiveSlot.innerHTML = '';
            lastAgyInteractiveSignature = '';
        }
        return;
    }
    const sig = JSON.stringify(interactive);
    if (sig === lastAgyInteractiveSignature) return;
    lastAgyInteractiveSignature = sig;

    const card = document.createElement('div');
    card.className = 'agy-interactive-card';

    if (interactive.type === 'ask_question') {
        const progress = interactive.progress ? `<span class="agy-int-badge">${escapeHtml(String(interactive.progress))}</span>` : '';
        const multiSelect = Boolean(interactive.multi_select);
        const hasWritein = Boolean(interactive.has_writein);
        const hasDismiss = Boolean(interactive.has_dismiss);

        card.innerHTML = `
            <div class="agy-int-header">
                <span>Pregunta de Antigravity</span>
                ${progress}
            </div>
            <div class="agy-int-title">${escapeHtml(String(interactive.question || 'Selecciona una opcion'))}</div>
            <div class="agy-int-options"></div>
            ${multiSelect ? `<div class="agy-int-actions"><button type="button" class="agy-btn-primary agy-multi-submit">${escapeHtml(String(interactive.submit_label || 'Enviar seleccion'))}</button></div>` : ''}
            ${(hasWritein || hasDismiss) ? `
                <div class="agy-int-writein">
                    ${hasWritein ? '<input type="text" class="agy-writein-input" placeholder="Escribir respuesta personalizada..." /><button type="button" class="agy-btn-primary agy-writein-send">Enviar</button>' : ''}
                    ${hasDismiss ? '<button type="button" class="agy-btn-ghost agy-dismiss-btn">Omitir</button>' : ''}
                </div>
            ` : ''}
        `;

        const optsBox = card.querySelector('.agy-int-options');
        const options = Array.isArray(interactive.options) ? interactive.options : [];
        const selectedIds = new Set(
            options.filter(o => o && o.checked).map(o => String(o.id))
        );

        options.forEach((opt, idx) => {
            const optId = String(opt.id != null ? opt.id : idx);
            const btn = document.createElement('button');
            btn.type = 'button';
            btn.className = `agy-option-btn ${selectedIds.has(optId) ? 'active' : ''}`;
            btn.innerText = opt.text || optId || `Opcion ${idx + 1}`;
            btn.addEventListener('click', () => {
                if (multiSelect) {
                    if (selectedIds.has(optId)) {
                        selectedIds.delete(optId);
                        btn.classList.remove('active');
                    } else {
                        selectedIds.add(optId);
                        btn.classList.add('active');
                    }
                } else {
                    sendAntigravityInteractiveReply({
                        type: 'ask_question',
                        option_id: optId
                    });
                }
            });
            optsBox.appendChild(btn);
        });

        const multiSubmit = card.querySelector('.agy-multi-submit');
        if (multiSubmit) {
            multiSubmit.addEventListener('click', () => {
                if (selectedIds.size === 0) return;
                sendAntigravityInteractiveReply({
                    type: 'ask_question',
                    option_ids: Array.from(selectedIds)
                });
            });
        }

        const writeInput = card.querySelector('.agy-writein-input');
        const writeSend = card.querySelector('.agy-writein-send');
        const dismissBtn = card.querySelector('.agy-dismiss-btn');
        if (writeSend && writeInput) {
            writeSend.addEventListener('click', () => {
                const txt = (writeInput.value || '').trim();
                if (!txt) return;
                sendAntigravityInteractiveReply({ type: 'ask_question', writein_text: txt });
            });
        }
        if (dismissBtn) {
            dismissBtn.addEventListener('click', () => {
                sendAntigravityInteractiveReply({ type: 'ask_question', action: 'dismiss' });
            });
        }
    } else if (interactive.type === 'permission_card' || interactive.type === 'plan_proceed') {
        const badgeText = interactive.badge || (interactive.type === 'plan_proceed' ? 'Plan listo' : 'Accion requerida');
        const titleText = interactive.title || (interactive.type === 'plan_proceed' ? 'Plan esperando aprobacion' : 'Autorizar accion en Antigravity');
        card.innerHTML = `
            <div class="agy-int-header">
                <span>${escapeHtml(String(badgeText))}</span>
            </div>
            <div class="agy-int-title">${escapeHtml(String(titleText))}</div>
            ${interactive.command ? `<pre class="agy-int-cmd">${escapeHtml(String(interactive.command))}</pre>` : ''}
            <div class="agy-int-actions"></div>
        `;
        const actionsBox = card.querySelector('.agy-int-actions');
        const actions = Array.isArray(interactive.actions) ? interactive.actions : [];
        actions.forEach((act, idx) => {
            const label = String(act.label || 'Accion');
            const testid = String(act.testid || '');
            const isDanger = /(deny|reject|cancel|rechazar|denegar)/i.test(`${label} ${testid}`);
            const btn = document.createElement('button');
            btn.type = 'button';
            btn.className = isDanger ? 'agy-btn-danger' : 'agy-btn-primary';
            btn.innerText = label;
            btn.addEventListener('click', () => {
                sendAntigravityInteractiveReply({
                    type: interactive.type,
                    action_index: typeof act.index === 'number' ? act.index : idx,
                    label: label,
                    testid: testid
                });
            });
            actionsBox.appendChild(btn);
        });
    }

    antigravityInteractiveSlot.innerHTML = '';
    antigravityInteractiveSlot.appendChild(card);
}

function updateBrainUI(cerebro, disponible = {}) {
    currentCerebro = (cerebro === 'antigravity') ? 'antigravity' : 'opencode';
    const open = document.getElementById('brain-open-btn');
    const agy = document.getElementById('brain-agy-btn');
    if (!open || !agy) return;
    open.classList.toggle('active', currentCerebro === 'opencode');
    agy.classList.toggle('active', currentCerebro === 'antigravity');
    if (disponible && typeof disponible.opencode === 'boolean') {
        open.title = disponible.opencode ? 'OpenCode corriendo en esta PC' : 'OpenCode no esta corriendo en esta PC';
    }
    agy.title = 'Cerebro Antigravity en la PC';
}

async function elegirCerebro(cerebro) {
    micStatusLabel.innerText = `Cambiando cerebro a ${cerebro === 'opencode' ? 'OpenCode' : 'Antigravity'}...`;
    try {
        const resp = await fetch('/api/cerebro', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ cerebro: cerebro })
        });
        const res = await resp.json();
        if (res && res.success) {
            updateBrainUI(res.cerebro, {});
            showWhatsAppToast('Cerebro actualizado', `Ahora TARS usa ${res.cerebro === 'opencode' ? 'OpenCode' : 'Antigravity'}`);
            micStatusLabel.innerText = 'Toca para hablar';
            if (modelsList && modelsModal && !modelsModal.classList.contains('hidden')) {
                loadModelsList();
            }
        } else {
            showWhatsAppToast('Cerebro', (res && res.error) ? res.error : 'No se pudo cambiar el cerebro');
            micStatusLabel.innerText = 'Toca para hablar';
        }
    } catch (e) {
        showWhatsAppToast('Error', 'Error comunicando con TARS para cambiar el cerebro');
        micStatusLabel.innerText = 'Toca para hablar';
    }
}

const brainOpenBtn = document.getElementById('brain-open-btn');
const brainAgyBtn = document.getElementById('brain-agy-btn');
if (brainOpenBtn) brainOpenBtn.addEventListener('click', () => elegirCerebro('opencode'));
if (brainAgyBtn) brainAgyBtn.addEventListener('click', () => elegirCerebro('antigravity'));

// ===== CARD DE PERMISO PENDIENTE DE OPENCODE =====
function updatePermissionCard(pending, chatId) {
    let card = document.getElementById('permission-card');
    if (!pending) {
        if (card) card.remove();
        return;
    }
    const rid = String(pending.id || pending.request_id || '');
    if (!rid || !chatContainer) {
        if (card) card.remove();
        return;
    }
    const key = `${chatId}:${rid}`;
    if (card && card.dataset.key === key) return;
    if (!card) {
        card = document.createElement('div');
        card.id = 'permission-card';
        card.className = 'message assistant permission-card';
        chatContainer.appendChild(card);
    }
    card.dataset.key = key;
    const recursos = Array.isArray(pending.resources) ? pending.resources.map(String) : [];
    const detalle = recursos.slice(0, 3).join(', ');
    card.innerHTML = `
        <div class="perm-title">Permiso pendiente</div>
        <div class="perm-body">TARS pide permiso para ${escapeHtml(pending.action || 'continuar')}${detalle ? `: ${escapeHtml(detalle)}` : ''}</div>
        <div class="perm-actions">
            <button class="perm-btn perm-once">Aprobar una vez</button>
            <button class="perm-btn perm-always">Aprobar siempre</button>
            <button class="perm-btn perm-reject">Rechazar</button>
        </div>
    `;
    card.querySelector('.perm-once').addEventListener('click', () => responderPermiso(chatId, rid, 'once'));
    card.querySelector('.perm-always').addEventListener('click', () => responderPermiso(chatId, rid, 'always'));
    card.querySelector('.perm-reject').addEventListener('click', () => responderPermiso(chatId, rid, 'reject'));
}

async function responderPermiso(chatId, requestId, decision) {
    const card = document.getElementById('permission-card');
    try {
        const resp = await fetch('/api/opencode/permission/reply', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ chat_id: chatId, request_id: requestId, decision: decision })
        });
        const res = await resp.json();
        if (res && res.success) {
            showWhatsAppToast('Permiso respondido', decision === 'reject' ? 'Permiso rechazado' : 'Permiso aprobado');
            if (card) card.remove();
        } else {
            showWhatsAppToast('Permiso', (res && res.error) ? res.error : 'No se pudo responder el permiso');
        }
    } catch (e) {
        showWhatsAppToast('Error', 'Error respondiendo el permiso');
    }
}

// ===== SELECTOR MULTI-PC (TAILSCALE / LAN) =====
const pcSelectorBtn = document.getElementById('pc-selector-btn');
const currentPcTitle = document.getElementById('current-pc-title');
const pcsModal = document.getElementById('pcs-modal');
const pcsModalOverlay = document.getElementById('pcs-modal-overlay');
const pcsModalClose = document.getElementById('pcs-modal-close');
const pcsList = document.getElementById('pcs-list');
const customPcNameInput = document.getElementById('custom-pc-name');
const customPcIpInput = document.getElementById('custom-pc-ip');
const addCustomPcBtn = document.getElementById('add-custom-pc-btn');

let activePcId = 'local';
let activePcName = 'PC';

function updateActivePcUI(pcInfo) {
    if (!pcInfo) return;
    activePcId = pcInfo.id || 'local';
    activePcName = pcInfo.name || 'PC';
    if (currentPcTitle) {
        currentPcTitle.innerText = activePcName;
    }
    if (pcSelectorBtn) {
        if (pcInfo.is_local) {
            pcSelectorBtn.classList.remove('remote-active');
        } else {
            pcSelectorBtn.classList.add('remote-active');
        }
        pcSelectorBtn.title = `PC activa: ${activePcName} (${pcInfo.ip || 'local'})`;
    }
}

function openPcsModal() {
    if (!pcsModal) return;
    pcsModal.classList.remove('hidden');
    loadPcsList();
}

function closePcsModal() {
    if (!pcsModal) return;
    pcsModal.classList.add('hidden');
}

async function loadPcsList() {
    if (!pcsList) return;
    renderModalLoading(pcsList, 'Buscando tus PCs en Tailscale...');
    try {
        const resp = await fetch('/api/pcs');
        if (!resp.ok) throw new Error('HTTP ' + resp.status);
        const data = await resp.json();
        if (data.active_pc) {
            updateActivePcUI(data.active_pc);
        }
        const pcs = data.pcs || [];
        if (pcs.length === 0) {
            pcsList.innerHTML = '<div class="empty-chats">No se encontraron PCs</div>';
            return;
        }
        pcsList.innerHTML = '';
        pcs.forEach(pc => {
            const card = document.createElement('div');
            card.className = `pc-item ${pc.active ? 'active' : ''}`;

            const statusDotClass = pc.tars_online ? 'online' : (pc.online ? 'online' : 'offline');
            const statusLabel = pc.is_local
                ? 'Esta PC • En línea'
                : (pc.tars_online ? 'Tailscale • TARS Activo' : (pc.online ? 'Tailscale • En línea' : 'Desconectada'));

            const activeBadge = pc.active
                ? '<span class="chat-item-badge">Conectada</span>'
                : '';

            const directLinkHtml = (!pc.is_local && pc.direct_url)
                ? `<a href="${escapeHtml(pc.direct_url)}" target="_blank" rel="noopener" class="pc-direct-link" title="Abrir servidor web de esta PC directo">Directo</a>`
                : '';

            card.innerHTML = `
                <div class="pc-item-left">
                    <div class="pc-item-title-row">
                        <span class="pc-status-dot ${statusDotClass}"></span>
                        <span class="pc-item-name">${escapeHtml(pc.name)}</span>
                    </div>
                    <div class="pc-item-sub">${escapeHtml(pc.ip)} • ${statusLabel}</div>
                </div>
                <div class="pc-item-right">
                    ${directLinkHtml}
                    ${activeBadge}
                </div>
            `;

            const directLinkEl = card.querySelector('.pc-direct-link');
            if (directLinkEl) {
                directLinkEl.addEventListener('click', (ev) => ev.stopPropagation());
            }
            card.addEventListener('click', () => {
                selectTargetPc(pc);
            });
            pcsList.appendChild(card);
        });
    } catch (e) {
        renderModalError(pcsList, 'Error consultando PCs disponibles', loadPcsList);
    }
}

async function selectTargetPc(pc) {
    closePcsModal();
    micStatusLabel.innerText = `Conectando con ${pc.name}...`;
    try {
        const resp = await fetch('/api/select_pc', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({
                id: pc.id,
                ip: pc.ip,
                name: pc.name,
                hostname: pc.hostname
            })
        });
        const res = await resp.json();
        if (res && res.success) {
            updateActivePcUI(res.active_pc);
            if (navigator.vibrate) navigator.vibrate([40, 40, 60]);
            removeProcessingBubble();
            renderedStepIndices.clear();
            currentSyncIndex = 0;
            activeChatId = '';
            await loadInitialChatTitle();
            await syncWithAntigravity();
            showWhatsAppToast(
                `Conectado a ${res.active_pc.name}`,
                `Ahora estás controlando Antigravity en ${res.active_pc.name} - ${res.active_pc.ip}`
            );
            micStatusLabel.innerText = 'Toca para hablar';
        }
    } catch (e) {
        micStatusLabel.innerText = 'Error cambiando de PC';
    }
}

async function addCustomPc() {
    if (!customPcIpInput) return;
    const ipVal = customPcIpInput.value.trim();
    const nameVal = customPcNameInput ? customPcNameInput.value.trim() : '';
    if (!ipVal) return;
    try {
        const resp = await fetch('/api/add_pc', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ ip: ipVal, name: nameVal })
        });
        const data = await resp.json();
        if (data && data.success) {
            customPcIpInput.value = '';
            if (customPcNameInput) customPcNameInput.value = '';
            if (data.active_pc) {
                updateActivePcUI(data.active_pc);
                renderedStepIndices.clear();
                currentSyncIndex = 0;
                activeChatId = '';
                loadInitialChatTitle();
                syncWithAntigravity();
            }
            closePcsModal();
            showWhatsAppToast(`PC agregada`, `Conectado a ${data.active_pc ? data.active_pc.name : ipVal}`);
        }
    } catch (e) {}
}

if (pcSelectorBtn) {
    pcSelectorBtn.addEventListener('click', openPcsModal);
}
if (pcsModalClose) {
    pcsModalClose.addEventListener('click', closePcsModal);
}
if (pcsModalOverlay) {
    pcsModalOverlay.addEventListener('click', closePcsModal);
}
if (addCustomPcBtn) {
    addCustomPcBtn.addEventListener('click', addCustomPc);
}

// ===== SISTEMA DE NOTIFICACIONES PUSH REALES (ESTILO WHATSAPP CON PESTAÑA CERRADA) =====
const notifyToggleBtn = document.getElementById('notify-toggle-btn');
const notifyBtnLabel = document.getElementById('notify-btn-label');
const waToastBanner = document.getElementById('wa-toast-banner');
const waToastTitle = document.getElementById('wa-toast-title');
const waToastText = document.getElementById('wa-toast-text');

let swRegistration = null;
let waToastTimer = null;
let wakeLockSentinel = null;

function urlBase64ToUint8Array(base64String) {
    const padding = '='.repeat((4 - base64String.length % 4) % 4);
    const base64 = (base64String + padding).replace(/-/g, '+').replace(/_/g, '/');
    const rawData = window.atob(base64);
    const outputArray = new Uint8Array(rawData.length);
    for (let i = 0; i < rawData.length; ++i) {
        outputArray[i] = rawData.charCodeAt(i);
    }
    return outputArray;
}

async function setupWebPushSubscription() {
    if (window.AndroidBridge || (navigator.userAgent && navigator.userAgent.includes('TARS-Android-Shell'))) {
        return false; // La app Android nativa nunca usa WebPush de Chrome / FCM
    }
    if (!('serviceWorker' in navigator)) return false;
    try {
        swRegistration = await navigator.serviceWorker.register('/sw.js');
        await navigator.serviceWorker.ready;
        if (!('PushManager' in window)) return false;

        const keyResp = await fetch('/api/vapid_public_key');
        const keyData = await keyResp.json();
        if (!keyData.public_key) return false;

        let sub = await swRegistration.pushManager.getSubscription();
        if (!sub) {
            sub = await swRegistration.pushManager.subscribe({
                userVisibleOnly: true,
                applicationServerKey: urlBase64ToUint8Array(keyData.public_key)
            });
        }
        await fetch('/api/push_subscribe', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify(sub)
        });
        isPushSubscribed = true;
        updateNotifyBtnUI(true);
        return true;
    } catch (e) {
        console.log('WebPush requiere HTTPS valido o app ntfy:', e);
        return false;
    }
}

let isPushSubscribed = false;
const NOTIF_STORAGE_KEY = 'tars_notifications_enabled';

function areNotificationsEnabled() {
    // Si estamos dentro del shell nativo Android, autocurar estado inicial si fue apagado por error
    if (window.AndroidBridge) {
        if (localStorage.getItem('tars_android_notif_v1_fixed') !== 'true') {
            localStorage.setItem(NOTIF_STORAGE_KEY, 'true');
            localStorage.setItem('tars_android_notif_v1_fixed', 'true');
            return true;
        }
    }
    const val = localStorage.getItem(NOTIF_STORAGE_KEY);
    if (val === null) {
        return ('Notification' in window && Notification.permission === 'granted') ||
               (window.AndroidBridge && typeof window.AndroidBridge.showNotification === 'function');
    }
    return val === 'true';
}

function updateNotifyBtnUI(pushActive = false) {
    if (!notifyToggleBtn) return;
    const enabled = areNotificationsEnabled();
    let hasPermission = false;
    if (window.AndroidBridge) {
        hasPermission = (typeof window.AndroidBridge.isNotificationPermissionGranted === 'function') ?
            window.AndroidBridge.isNotificationPermissionGranted() : true;
    } else {
        hasPermission = pushActive || ('Notification' in window && Notification.permission === 'granted');
    }

    if (enabled && hasPermission) {
        notifyToggleBtn.classList.add('active');
        if (notifyBtnLabel) notifyBtnLabel.innerText = 'Notif: ON';
    } else {
        notifyToggleBtn.classList.remove('active');
        if (notifyBtnLabel) notifyBtnLabel.innerText = 'Notif: OFF';
    }
}
updateNotifyBtnUI();
if (areNotificationsEnabled() && 'Notification' in window && Notification.permission === 'granted' && !window.AndroidBridge) {
    setupWebPushSubscription();
}

function cleanPreviewText(raw) {
    if (!raw) return 'Nuevo mensaje recibido';
    return raw
        .replace(/```[\s\S]*?```/g, '[Código] ')
        .replace(/[*#_`~>]/g, '')
        .replace(/\[(.*?)\]\([^\)]+\)/g, '$1')
        .replace(/\s+/g, ' ')
        .trim()
        .slice(0, 160);
}

function showWhatsAppToast(title, bodyText) {
    if (!waToastBanner) return;
    if (waToastTitle) waToastTitle.innerText = title;
    if (waToastText) waToastText.innerText = bodyText;
    waToastBanner.classList.remove('hidden');
    if (waToastTimer) clearTimeout(waToastTimer);
    waToastTimer = setTimeout(() => {
        waToastBanner.classList.add('hidden');
    }, 5500);
}

if (waToastBanner) {
    waToastBanner.addEventListener('click', () => {
        waToastBanner.classList.add('hidden');
        chatContainer.scrollTop = chatContainer.scrollHeight;
    });
}

async function triggerPhoneNotification(rawContent, customTitle = null, stepIndex = null) {
    if (!areNotificationsEnabled()) {
        return;
    }

    const chatName = (currentChatTitle && currentChatTitle.innerText) ? currentChatTitle.innerText : 'Antigravity';
    const title = customTitle || `TARS - ${activePcName} • ${chatName}`;
    const body = cleanPreviewText(rawContent);

    if (!isMobileVoiceMuted) {
        try {
            const chime = new Audio('/static/wa_notify.wav');
            chime.volume = 0.85;
            chime.play().catch(() => {});
        } catch (e) {}
    }

    if (navigator.vibrate) {
        navigator.vibrate([300, 120, 300, 120, 400]);
    }
    showWhatsAppToast(title, body);

    if (window.AndroidBridge && typeof window.AndroidBridge.showNotification === 'function') {
        try {
            window.AndroidBridge.showNotification(title, body);
        } catch (e) {
            console.warn('Error despachando notificacion por AndroidBridge:', e);
        }
        return;
    }

    if (isPushSubscribed) {
        return;
    }

    if ('Notification' in window && Notification.permission === 'granted') {
        // Tag único para que Chrome reemplace en vez de apilar decenas de notificaciones "tars"
        const notifTag = 'tars-latest-notification';
        const options = {
            body: body,
            icon: '/static/icon-192.png',
            badge: '/static/icon-192.png',
            vibrate: [300, 120, 300, 120, 400],
            requireInteraction: false,
            tag: notifTag,
            renotify: true,
            actions: [
                {
                    action: 'toggle_voice',
                    title: isMobileVoiceMuted ? 'Activar voz' : 'Silenciar voz'
                },
                {
                    action: 'open',
                    title: 'Abrir TARS'
                }
            ]
        };
        try {
            if (swRegistration && swRegistration.showNotification) {
                await swRegistration.showNotification(title, options);
                return;
            }
        } catch (e) {}
        try {
            new Notification(title, options);
        } catch (e) {}
    }
}

async function acquireWakeLock(enable) {
    if (!('wakeLock' in navigator)) return;
    try {
        if (enable && !wakeLockSentinel) {
            wakeLockSentinel = await navigator.wakeLock.request('screen');
        } else if (!enable && wakeLockSentinel) {
            await wakeLockSentinel.release();
            wakeLockSentinel = null;
        }
    } catch (e) {}
}

async function toggleNotifications() {
    const isCurrentlyActive = notifyToggleBtn && notifyToggleBtn.classList.contains('active');

    if (isCurrentlyActive) {
        // APAGAR notificaciones
        localStorage.setItem(NOTIF_STORAGE_KEY, 'false');
        updateNotifyBtnUI(false);
        if (navigator.vibrate) navigator.vibrate([80]);

        // 1. Dar de baja en PushManager y desuscribir en el servidor
        if ('serviceWorker' in navigator) {
            try {
                const reg = await navigator.serviceWorker.ready;
                if (reg && reg.pushManager) {
                    const sub = await reg.pushManager.getSubscription();
                    if (sub) {
                        await fetch('/api/push_unsubscribe', {
                            method: 'POST',
                            headers: { 'Content-Type': 'application/json' },
                            body: JSON.stringify(sub)
                        }).catch(() => {});
                        await sub.unsubscribe().catch(() => {});
                    }
                }
            } catch (e) {}
        }
        isPushSubscribed = false;

        // 2. Limpiar notificaciones activas en el dispositivo
        if (swRegistration && swRegistration.getNotifications) {
            try {
                const notifs = await swRegistration.getNotifications();
                notifs.forEach(n => n.close());
            } catch (e) {}
        }
        if (window.AndroidBridge && typeof window.AndroidBridge.clearNotifications === 'function') {
            try {
                window.AndroidBridge.clearNotifications();
            } catch (e) {}
        }
        showWhatsAppToast('TARS Notificaciones', 'Notificaciones apagadas.');
        return;
    }

    // ENCENDER notificaciones
    localStorage.setItem(NOTIF_STORAGE_KEY, 'true');
    unlockMobileAudio();
    if (navigator.vibrate) navigator.vibrate([200, 100, 200]);

    if (window.AndroidBridge) {
        let hasPerm = true;
        if (typeof window.AndroidBridge.isNotificationPermissionGranted === 'function') {
            hasPerm = window.AndroidBridge.isNotificationPermissionGranted();
        }
        if (!hasPerm) {
            if (typeof window.AndroidBridge.requestNotificationPermission === 'function') {
                window.AndroidBridge.requestNotificationPermission();
            }
            if (typeof window.AndroidBridge.openNotificationSettings === 'function') {
                showWhatsAppToast('Ajustes de Notificación', 'Abrí los ajustes de Android para permitir notificaciones de TARS.');
                window.AndroidBridge.openNotificationSettings();
                return;
            }
        }
        updateNotifyBtnUI(true);
        showWhatsAppToast('TARS Android', 'Notificaciones nativas activadas (sin duplicados de Google).');
        if (typeof window.AndroidBridge.showNotification === 'function') {
            window.AndroidBridge.showNotification('TARS', 'Notificaciones nativas activadas (sin duplicados).');
        }
        return;
    }

    if ('Notification' in window && Notification.permission !== 'granted') {
        try {
            const res = await Notification.requestPermission();
            if (res !== 'granted') {
                localStorage.setItem(NOTIF_STORAGE_KEY, 'false');
                updateNotifyBtnUI(false);
                showWhatsAppToast('Permiso Denegado', 'Permiso denegado por el navegador.');
                return;
            }
        } catch (e) {}
    }

    const pushOk = await setupWebPushSubscription();
    updateNotifyBtnUI(pushOk);
    showWhatsAppToast(
        'TARS Notificaciones',
        'Notificaciones activadas. En 5 seg recibirás una prueba.'
    );

    try {
        await fetch('/api/test_notify', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ delay: 5 })
        });
    } catch (e) {}
}

if (notifyToggleBtn) {
    notifyToggleBtn.addEventListener('click', toggleNotifications);
}

if (waToastBanner) {
    waToastBanner.addEventListener('click', () => {
        if ('Notification' in window && Notification.permission !== 'granted' && areNotificationsEnabled()) {
            toggleNotifications();
        }
    });
}

if ('Notification' in window && Notification.permission !== 'granted' && areNotificationsEnabled() && !window.AndroidBridge) {
    setTimeout(() => {
        showWhatsAppToast(
            'TOCA ACÁ PARA ACTIVAR ALERTAS',
            'Toca este cartel verde para habilitar las notificaciones y vibración de Android.'
        );
    }, 800);
}

document.addEventListener('click', () => {
    if ('Notification' in window && Notification.permission === 'default' && areNotificationsEnabled()) {
        Notification.requestPermission().then(() => {
            updateNotifyBtnUI();
            setupWebPushSubscription();
        }).catch(() => {});
    }
}, { once: true });

// Sincronizacion en tiempo real con la sesion activa de Antigravity (con lock anti-duplicados)
let currentSyncIndex = 0;
let isSyncing = false;
let lastProgressToastTs = 0;
let lastProgressToastStep = 0;
const renderedStepIndices = new Set();

const networkLatencyBadge = document.getElementById('network-latency-badge');
const connectionStatusDot = document.getElementById('connection-status-dot');
const connectionBanner = document.getElementById('connection-banner');
const connectionBannerText = document.getElementById('connection-banner-text');
const connectionRetryBtn = document.getElementById('connection-retry-btn');
const connectionSwitchBtn = document.getElementById('connection-switch-btn');

let consecutiveSyncFailures = 0;
let wasConnectionLost = false;

function updateConnectionBanner(state) {
    if (!connectionBanner) return;
    if (state === 'online') {
        connectionBanner.classList.add('hidden');
        connectionBanner.classList.remove('offline', 'reconnecting');
        if (wasConnectionLost) {
            wasConnectionLost = false;
            showWhatsAppToast('Conexion restablecida', 'TARS vuelve a estar en linea.');
        }
        return;
    }
    wasConnectionLost = true;
    connectionBanner.classList.remove('hidden', 'offline', 'reconnecting');
    connectionBanner.classList.add(state);
    if (connectionBannerText) {
        connectionBannerText.innerText = state === 'reconnecting'
            ? 'Reconectando con el servidor TARS...'
            : 'Sin conexion con el servidor TARS';
    }
}

if (connectionRetryBtn) {
    connectionRetryBtn.addEventListener('click', () => {
        if (connectionBannerText) connectionBannerText.innerText = 'Reintentando conexion...';
        syncWithAntigravity();
    });
}
if (connectionSwitchBtn) {
    connectionSwitchBtn.addEventListener('click', () => {
        openLocalModeModal();
    });
}

window.addEventListener('offline', () => {
    consecutiveSyncFailures = 2;
    updateNetworkLatency(null, false);
});
window.addEventListener('online', () => {
    if (connectionBannerText) connectionBannerText.innerText = 'Red detectada. Reconectando...';
    syncWithAntigravity();
});

function updateNetworkLatency(latencyMs, isOnline) {
    if (!networkLatencyBadge) return;
    if (!isOnline) {
        consecutiveSyncFailures += 1;
        const isReconnecting = navigator.onLine !== false && consecutiveSyncFailures < 2;
        if (isReconnecting) {
            networkLatencyBadge.innerText = 'RECON...';
            networkLatencyBadge.className = 'network-latency-badge reconnecting';
            networkLatencyBadge.title = 'Reconectando con el servidor TARS...';
            if (connectionStatusDot) {
                connectionStatusDot.className = 'status-indicator reconnecting';
            }
            updateConnectionBanner('reconnecting');
        } else {
            networkLatencyBadge.innerText = 'OFFLINE';
            networkLatencyBadge.className = 'network-latency-badge offline';
            networkLatencyBadge.title = 'Desconectado del servidor TARS. Reintentando conexion...';
            if (connectionStatusDot) {
                connectionStatusDot.className = 'status-indicator offline';
            }
            updateConnectionBanner('offline');
        }
        return;
    }
    consecutiveSyncFailures = 0;
    updateConnectionBanner('online');
    networkLatencyBadge.innerText = `${latencyMs} ms`;
    networkLatencyBadge.title = `Latencia en tiempo real: ${latencyMs} ms`;
    if (connectionStatusDot) {
        connectionStatusDot.className = 'status-indicator online';
    }
    if (latencyMs < 120) {
        networkLatencyBadge.className = 'network-latency-badge good';
    } else if (latencyMs < 350) {
        networkLatencyBadge.className = 'network-latency-badge fair';
    } else {
        networkLatencyBadge.className = 'network-latency-badge poor';
    }
}

async function syncWithAntigravity() {
    if (isSyncing) return;
    isSyncing = true;
    const tStart = performance.now();
    try {
        const resp = await fetch(`/api/sync?last_index=${currentSyncIndex}&chat_id=${encodeURIComponent(activeChatId)}`);
        const latencyMs = Math.round(performance.now() - tStart);
        if (!resp.ok) {
            updateNetworkLatency(null, false);
            return;
        }
        updateNetworkLatency(latencyMs, true);
        const data = await resp.json();

        if (data.active_pc) {
            updateActivePcUI(data.active_pc);
        }

        if (data.chat_id && activeChatId && data.chat_id !== activeChatId && !data.chat_changed) {
            // Ignorar respuestas que pertenezcan a otro chat para evitar que se mezclen
            return;
        }

        if (data.chat_id) {
            activeChatId = data.chat_id;
        }
        if (data.current_model) {
            updateCurrentModelUI(data.current_model);
        }

        if (typeof data.pc_audio_muted === 'boolean' && data.pc_audio_muted !== isPcSoundMuted) {
            updatePcSoundUI(data.pc_audio_muted);
        }

        if (typeof data.mobile_voice_muted === 'boolean' && data.mobile_voice_muted !== isMobileVoiceMuted) {
            updateMobileVoiceUI(data.mobile_voice_muted);
        }

        if (data.tars_mode && data.tars_mode !== currentTarsMode) {
            updatePcModeUI(data.tars_mode);
        }

        if (data.processing_info && data.processing_info.is_processing) {
            updateProcessingBubble(data.processing_info);
            const actDesc = data.processing_info.tool_action || "Pensando...";
            const stepsCnt = data.processing_info.steps_count || 1;
            micStatusLabel.innerText = `Paso ${stepsCnt}: ${actDesc}`;
            if (cancelProcBtn) cancelProcBtn.classList.add('active-danger');
            if (cancelProcLabel && !isRecording) cancelProcLabel.innerText = 'Cortar IA';
            acquireWakeLock(true);
        } else {
            removeProcessingBubble();
            acquireWakeLock(false);
            if (!isRecording && !activeFetchController) {
                if (cancelProcBtn) cancelProcBtn.classList.remove('active-danger');
                if (cancelProcLabel) cancelProcLabel.innerText = 'Cortar';
            }
            if (!isRecording && micStatusLabel.innerText.startsWith("Paso ")) {
                micStatusLabel.innerText = 'Toca para hablar';
            }
        }

        // Card de permiso pendiente de OpenCode y estado interactivo de Antigravity
        updatePermissionCard(data.permission_pending || null, data.chat_id || activeChatId);
        if (data.permissions_preset) {
            updatePermissionsUI(data.permissions_preset);
        }
        if (typeof data.freefall_drive_enabled === 'boolean') {
            updateFreeFallUI(data.freefall_drive_enabled);
        }
        renderAntigravityInteractiveCard(data.antigravity_interactive || null);

        if (data.chat_changed) {
            if (chatContainer) {
                chatContainer.innerHTML = `
                    <div class="chat-loading-placeholder">
                        <div class="loading-spinner"></div>
                        <span>Cambiando chats, por favor espere...</span>
                    </div>
                `;
            }
            if (micStatusLabel) {
                micStatusLabel.innerText = 'Cambiando chats, por favor espere...';
            }
            renderedStepIndices.clear();
            currentSyncIndex = data.step_index || 0;
            await loadInitialChatTitle();
            if (micStatusLabel) micStatusLabel.innerText = 'Toca para hablar';
        } else if (data.has_new && data.step_index > currentSyncIndex && !renderedStepIndices.has(data.step_index)) {
            if (data.chat_id && activeChatId && data.chat_id !== activeChatId) {
                return;
            }
            removeProcessingBubble();
            clearUserCancelChips();
            if (cancelProcBtn && !isRecording) cancelProcBtn.classList.remove('active-danger');
            if (cancelProcLabel && !isRecording) cancelProcLabel.innerText = 'Cortar';
            const isFirstLoad = (currentSyncIndex === 0);
            currentSyncIndex = data.step_index;
            renderedStepIndices.add(data.step_index);
            appendMessage('assistant', data.content, data.media, data.audio_url, !isFirstLoad);
            if (!isFirstLoad && data.content) {
                triggerPhoneNotification(data.content, null, data.step_index);
            }
            micStatusLabel.innerText = 'Toca para hablar';
        } else if (data.step_index && currentSyncIndex === 0) {
            currentSyncIndex = data.step_index;
            renderedStepIndices.add(data.step_index);
        }
    } catch (e) {
        updateNetworkLatency(null, false);
    } finally {
        isSyncing = false;
    }
}

// Si estamos dentro del shell nativo Android, desuscribir WebPush del WebView para evitar doble aviso
if (window.AndroidBridge && 'serviceWorker' in navigator) {
    navigator.serviceWorker.ready.then(async (reg) => {
        try {
            if (reg && reg.pushManager) {
                const sub = await reg.pushManager.getSubscription();
                if (sub) {
                    await fetch('/api/push_unsubscribe', {
                        method: 'POST',
                        headers: { 'Content-Type': 'application/json' },
                        body: JSON.stringify({ endpoint: sub.endpoint })
                    }).catch(() => {});
                    await sub.unsubscribe().catch(() => {});
                }
            }
        } catch (e) {}
    }).catch(() => {});
}

loadInitialChatTitle();
loadInitialConnectionMode();
setInterval(syncWithAntigravity, 1500);
syncWithAntigravity();

// Interceptor global de enlaces y descargas para compatibilidad universal (Android WebView + Chrome)
document.addEventListener('click', (e) => {
    const copyBtn = e.target.closest('.copy-code-btn');
    if (copyBtn) {
        e.preventDefault();
        e.stopPropagation();
        if (typeof window.copyCode === 'function') {
            window.copyCode(copyBtn);
        }
        return;
    }

    const a = e.target.closest('a');
    if (!a) return;

    const href = a.getAttribute('href');
    if (!href || href === '#' || href.startsWith('javascript:')) return;

    // 1. Descarga de archivos locales (/api/download o /api/download_app o clases de archivo)
    if (href.startsWith('/api/download') || href.includes('download_app') || href.startsWith('file:///api/') || a.classList.contains('inline-file-link') || a.classList.contains('file-card') || a.hasAttribute('download')) {
        e.preventDefault();
        e.stopPropagation();
        let fname = a.getAttribute('download') || a.innerText.replace(/\[Descargar\]/g, '').trim() || 'archivo';
        if (fname === 'download_app' || href.includes('download_app') || href.endsWith('.apk')) {
            fname = 'TARS-Assistant.apk';
        }
        triggerFileDownload(href, fname);
        return;
    }

    // 2. Enlaces a APK de TARS (directo de GitHub o del servidor)
    if (href.includes('TARS-Assistant.apk') || href.endsWith('.apk')) {
        e.preventDefault();
        e.stopPropagation();
        triggerFileDownload('/api/download_app', 'TARS-Assistant.apk');
        return;
    }

    // 3. Enlaces externos web (https://...)
    if (href.startsWith('http://') || href.startsWith('https://')) {
        if (window.AndroidBridge && typeof window.AndroidBridge.openUrl === 'function') {
            e.preventDefault();
            e.stopPropagation();
            window.AndroidBridge.openUrl(href);
            return;
        }

        if (isAndroidApp) {
            e.preventDefault();
            e.stopPropagation();
            showExternalLinkModal(href);
            return;
        }

        a.target = '_blank';
        a.rel = 'noopener noreferrer';
    }
}, true);

// =========================================================================
// MODO LLAMADA DE VOZ EN TIEMPO REAL (WebSocket /ws/voice_call)
// =========================================================================
class VoiceCallClient {
    constructor(elements) {
        this.els = elements || {};
        this.targetSampleRate = 16000;
        this.ws = null;
        this.audioCtx = null;
        this.micStream = null;
        this.mediaSource = null;
        this.captureNode = null;
        this.captureGain = null;
        this.playbackGain = null;
        this.playbackCompressor = null;
        this.workletUrl = null;
        this.activePlaybackSources = new Set();
        this.nextPlayTime = 0;
        this.isMuted = false;
        this.isAgentMuted = false;
        this.isSpeakerOn = true;
        this.isCalling = false;
        this.isTearingDown = false;
        this.hadServerError = false;
        this.timerInterval = null;
        this.callStartedAt = 0;
        this.state = 'idle';
    }

    buildWebSocketUrl() {
        const proto = window.location.protocol === 'https:' ? 'wss:' : 'ws:';
        const q = (typeof activeChatId === 'string' && activeChatId) ? `?chat_id=${encodeURIComponent(activeChatId)}` : '';
        return `${proto}//${window.location.host}/ws/voice_call${q}`;
    }

    setState(state, subtitleText = '') {
        this.state = state;
        const { statusPill, statusText, avatar, subtitle } = this.els;

        if (statusPill) {
            statusPill.classList.remove('connecting', 'active', 'muted', 'error');
            if (state === 'connecting' || state === 'active' || state === 'muted' || state === 'error') {
                statusPill.classList.add(state);
            }
        }
        if (avatar) {
            avatar.classList.remove('connecting', 'active', 'muted', 'error');
            if (state === 'connecting' || state === 'active' || state === 'muted' || state === 'error') {
                avatar.classList.add(state);
            }
        }
        if (statusText) {
            if (state === 'connecting') statusText.innerText = 'Conectando';
            else if (state === 'active') statusText.innerText = 'En llamada';
            else if (state === 'muted') statusText.innerText = 'Silenciado';
            else if (state === 'error') statusText.innerText = 'Error';
            else statusText.innerText = 'Finalizada';
        }
        if (subtitle && subtitleText) {
            subtitle.innerText = subtitleText;
        }
    }

    updateMuteUI() {
        const { muteBtn, micOnIcon, micOffIcon, muteLabel } = this.els;
        if (muteBtn) {
            muteBtn.classList.toggle('is-muted', this.isMuted);
            muteBtn.title = this.isMuted ? 'Activar microfono' : 'Silenciar microfono';
            muteBtn.setAttribute('aria-label', this.isMuted ? 'Activar microfono' : 'Silenciar microfono');
        }
        if (micOnIcon) micOnIcon.style.display = this.isMuted ? 'none' : 'inline';
        if (micOffIcon) micOffIcon.style.display = this.isMuted ? 'inline' : 'none';
        if (muteLabel) muteLabel.innerText = this.isMuted ? 'Silenciado' : 'Microfono';

        if (this.isCalling && this.ws && this.ws.readyState === WebSocket.OPEN) {
            if (this.isMuted) {
                this.setState('muted', 'Microfono silenciado');
            } else {
                this.setState('active', 'Audio bidireccional activo');
            }
        }
    }

    formatDuration(totalSeconds) {
        const mins = Math.floor(totalSeconds / 60);
        const secs = totalSeconds % 60;
        return `${String(mins).padStart(2, '0')}:${String(secs).padStart(2, '0')}`;
    }

    startTimer() {
        this.stopTimer();
        this.callStartedAt = Date.now();
        if (this.els.timer) {
            this.els.timer.innerText = '00:00';
        }
        this.timerInterval = setInterval(() => {
            if (!this.els.timer) return;
            const elapsed = Math.max(0, Math.floor((Date.now() - this.callStartedAt) / 1000));
            this.els.timer.innerText = this.formatDuration(elapsed);
        }, 500);
    }

    stopTimer() {
        if (this.timerInterval) {
            clearInterval(this.timerInterval);
            this.timerInterval = null;
        }
    }

    showOverlay() {
        if (this.els.overlay) {
            this.els.overlay.classList.remove('hidden');
        }
    }

    hideOverlay() {
        if (this.els.overlay) {
            this.els.overlay.classList.add('hidden');
        }
    }

    async acquireMicrophone() {
        if (!navigator.mediaDevices || !navigator.mediaDevices.getUserMedia) {
            throw new Error('El navegador no soporta captura de audio (requiere HTTPS).');
        }
        const preferredConstraints = {
            audio: {
                echoCancellation: true,
                noiseSuppression: true,
                autoGainControl: true,
                sampleRate: this.targetSampleRate
            }
        };
        try {
            return await navigator.mediaDevices.getUserMedia(preferredConstraints);
        } catch (err) {
            if (err && (err.name === 'OverconstrainedError' || err.name === 'NotSupportedError')) {
                return await navigator.mediaDevices.getUserMedia({
                    audio: {
                        echoCancellation: true,
                        noiseSuppression: true,
                        autoGainControl: true
                    }
                });
            }
            throw err;
        }
    }

    float32ToPcmInt16Buffer(inputData, inputSampleRate) {
        let samples = inputData;
        if (inputSampleRate && inputSampleRate !== this.targetSampleRate) {
            const ratio = inputSampleRate / this.targetSampleRate;
            const outLength = Math.max(1, Math.floor(inputData.length / ratio));
            const resampled = new Float32Array(outLength);
            for (let i = 0; i < outLength; i++) {
                const srcPos = i * ratio;
                const idx0 = Math.floor(srcPos);
                const idx1 = Math.min(idx0 + 1, inputData.length - 1);
                const frac = srcPos - idx0;
                resampled[i] = inputData[idx0] + (inputData[idx1] - inputData[idx0]) * frac;
            }
            samples = resampled;
        }

        const pcmBuffer = new ArrayBuffer(samples.length * 2);
        const view = new DataView(pcmBuffer);
        for (let i = 0; i < samples.length; i++) {
            const boosted = Math.tanh(samples[i] * 1.8);
            const clamped = Math.max(-1, Math.min(1, boosted));
            const intVal = clamped < 0 ? clamped * 0x8000 : clamped * 0x7FFF;
            view.setInt16(i * 2, intVal, true);
        }
        return pcmBuffer;
    }

    sendMicSamples(float32Chunk) {
        if (!this.isCalling || this.isMuted || !this.ws || this.ws.readyState !== WebSocket.OPEN) {
            return;
        }
        if (!float32Chunk || float32Chunk.length === 0) return;
        const rate = this.audioCtx ? this.audioCtx.sampleRate : this.targetSampleRate;
        const pcmBuffer = this.float32ToPcmInt16Buffer(float32Chunk, rate);
        try {
            this.ws.send(pcmBuffer);
        } catch (err) {
            console.warn('[VoiceCall] Error enviando chunk PCM:', err);
        }
    }

    async setupCapturePipeline() {
        const AudioContextClass = window.AudioContext || window.webkitAudioContext;
        if (!AudioContextClass) {
            throw new Error('AudioContext no disponible en este navegador.');
        }

        try {
            this.audioCtx = new AudioContextClass({ sampleRate: this.targetSampleRate });
        } catch (e) {
            this.audioCtx = new AudioContextClass();
        }

        if (this.audioCtx.state === 'suspended') {
            await this.audioCtx.resume();
        }

        this.nextPlayTime = this.audioCtx.currentTime + 0.04;
        this.mediaSource = this.audioCtx.createMediaStreamSource(this.micStream);
        this.captureGain = this.audioCtx.createGain();
        this.captureGain.gain.value = 0;
        this.captureGain.connect(this.audioCtx.destination);

        if (this.audioCtx.audioWorklet && typeof AudioWorkletNode !== 'undefined') {
            try {
                await this.audioCtx.audioWorklet.addModule('/static/voice_call_worklet.js?v=9.4');

                const workletNode = new AudioWorkletNode(this.audioCtx, 'voice-call-pcm-processor');
                workletNode.port.onmessage = (event) => {
                    if (event.data) {
                        this.sendMicSamples(event.data);
                    }
                };
                this.mediaSource.connect(workletNode);
                workletNode.connect(this.captureGain);
                this.captureNode = workletNode;
                return;
            } catch (workletErr) {
                console.warn('[VoiceCall] AudioWorklet no disponible, usando ScriptProcessorNode:', workletErr);
                if (this.workletUrl) {
                    try { URL.revokeObjectURL(this.workletUrl); } catch (e) {}
                    this.workletUrl = null;
                }
            }
        }

        // Fallback compatible con navegadores/WebViews sin AudioWorklet
        const scriptNode = this.audioCtx.createScriptProcessor(2048, 1, 1);
        scriptNode.onaudioprocess = (event) => {
            const inputBuffer = event.inputBuffer;
            if (inputBuffer && inputBuffer.numberOfChannels > 0) {
                this.sendMicSamples(inputBuffer.getChannelData(0));
            }
        };
        this.mediaSource.connect(scriptNode);
        scriptNode.connect(this.captureGain);
        this.captureNode = scriptNode;
    }

    enqueuePcmPlayback(arrayBuffer) {
        if (!this.audioCtx || !arrayBuffer || arrayBuffer.byteLength < 2) return;
        if (this.audioCtx.state === 'suspended') {
            this.audioCtx.resume().catch(() => {});
        }

        const sampleCount = Math.floor(arrayBuffer.byteLength / 2);
        if (sampleCount <= 0) return;

        const view = new DataView(arrayBuffer);
        const float32 = new Float32Array(sampleCount);
        for (let i = 0; i < sampleCount; i++) {
            float32[i] = view.getInt16(i * 2, true) / 32768.0;
        }

        const audioBuffer = this.audioCtx.createBuffer(1, sampleCount, this.targetSampleRate);
        audioBuffer.getChannelData(0).set(float32);

        if (!this.playbackGain || !this.playbackCompressor) {
            this.playbackGain = this.audioCtx.createGain();
            this.playbackGain.gain.value = 2.4;
            this.playbackCompressor = this.audioCtx.createDynamicsCompressor();
            this.playbackCompressor.threshold.value = -14;
            this.playbackCompressor.knee.value = 12;
            this.playbackCompressor.ratio.value = 4;
            this.playbackCompressor.attack.value = 0.005;
            this.playbackCompressor.release.value = 0.12;
            this.playbackGain.connect(this.playbackCompressor);
            this.playbackCompressor.connect(this.audioCtx.destination);
        }

        const source = this.audioCtx.createBufferSource();
        source.buffer = audioBuffer;
        source.connect(this.playbackGain);

        const now = this.audioCtx.currentTime;
        if (this.nextPlayTime < now + 0.015) {
            this.nextPlayTime = now + 0.03;
        } else if (this.nextPlayTime - now > 0.75) {
            this.nextPlayTime = now + 0.05;
        }

        source.start(this.nextPlayTime);
        this.nextPlayTime += audioBuffer.duration;

        this.activePlaybackSources.add(source);
        source.onended = () => {
            this.activePlaybackSources.delete(source);
        };
    }

    stopAllPlayback() {
        this.activePlaybackSources.forEach((src) => {
            try { src.stop(); } catch (e) {}
            try { src.disconnect(); } catch (e) {}
        });
        this.activePlaybackSources.clear();
        this.nextPlayTime = 0;
    }

    async startCall() {
        if (this.isCalling) return;
        this.isCalling = true;
        this.isTearingDown = false;
        this.isMuted = false;
        this.hadServerError = false;

        if (typeof stopCurrentAudio === 'function') stopCurrentAudio();
        if (typeof stopWakeWordListening === 'function') stopWakeWordListening();
        if (typeof isRecording !== 'undefined' && isRecording && typeof stopRecording === 'function') {
            stopRecording();
        }

        if (typeof acquireWakeLock === 'function') acquireWakeLock(true);
        if (window.AndroidBridge && typeof window.AndroidBridge.acquireCallWakeLock === 'function') {
            try { window.AndroidBridge.acquireCallWakeLock(); } catch (e) {}
        }
        if (window.AndroidBridge && typeof window.AndroidBridge.isCallSpeakerphoneOn === 'function') {
            try { this.isSpeakerOn = Boolean(window.AndroidBridge.isCallSpeakerphoneOn()); } catch (e) {}
        } else {
            this.isSpeakerOn = true;
        }
        this.updateSpeakerUI();

        if (this.els.timer) this.els.timer.innerText = '00:00';
        this.updateMuteUI();
        this.setState('connecting', 'Solicitando acceso al microfono...');
        this.showOverlay();

        try {
            this.micStream = await this.acquireMicrophone();
            if (!this.isCalling) {
                this.cleanupResources();
                return;
            }

            this.setState('connecting', 'Conectando con Antigravity...');
            await this.setupCapturePipeline();
            if (!this.isCalling) {
                this.cleanupResources();
                return;
            }

            const wsUrl = this.buildWebSocketUrl();
            const ws = new WebSocket(wsUrl);
            ws.binaryType = 'arraybuffer';
            this.ws = ws;

            ws.onopen = () => {
                if (!this.isCalling) {
                    try { ws.close(1000, 'Cancelled'); } catch (e) {}
                    return;
                }
                this.startTimer();
                if (this.isMuted) {
                    this.setState('muted', 'Microfono silenciado');
                } else {
                    this.setState('active', 'Audio bidireccional activo');
                }
            };

            ws.onmessage = async (event) => {
                if (!this.isCalling) return;
                if (event.data instanceof ArrayBuffer) {
                    this.enqueuePcmPlayback(event.data);
                } else if (typeof Blob !== 'undefined' && event.data instanceof Blob) {
                    try {
                        const buf = await event.data.arrayBuffer();
                        this.enqueuePcmPlayback(buf);
                    } catch (e) {}
                } else if (typeof event.data === 'string') {
                    try {
                        const msg = JSON.parse(event.data);
                        if (msg && msg.type === 'ended') {
                            this.hangup();
                        } else if (msg && msg.type === 'status') {
                            if (typeof msg.agent_muted === 'boolean') {
                                this.isAgentMuted = msg.agent_muted;
                                this.updateAgentMuteUI();
                            }
                            if (msg.warning && this.els.subtitle) {
                                this.els.subtitle.innerText = msg.warning;
                            } else if (msg.speaker && this.els.subtitle && !this.isMuted) {
                                this.els.subtitle.innerText = `Hablando: ${msg.speaker}`;
                            }
                        } else if (msg && msg.error) {
                            this.hadServerError = true;
                            this.setState('error', msg.error);
                        } else if (msg && msg.message && this.els.subtitle) {
                            this.els.subtitle.innerText = msg.message;
                        }
                    } catch (e) {}
                }
            };

            ws.onerror = () => {
                if (this.isCalling && this.state === 'connecting') {
                    this.setState('error', 'No se pudo conectar con el servidor de llamada.');
                }
            };

            ws.onclose = () => {
                if (this.isCalling && !this.isTearingDown) {
                    if (this.hadServerError) {
                        this.cleanupResources();
                        setTimeout(() => {
                            if (this.isCalling && !this.isTearingDown) {
                                this.hangup();
                            }
                        }, 2400);
                    } else {
                        this.hangup();
                    }
                }
            };
        } catch (err) {
            console.error('[VoiceCall] Error iniciando llamada:', err);
            const errMsg = (err && err.message) ? err.message : 'No se pudo iniciar la llamada.';
            this.setState('error', errMsg);
            setTimeout(() => {
                if (this.isCalling && this.state === 'error') {
                    this.hangup();
                }
            }, 2200);
        }
    }

    toggleMute() {
        if (!this.isCalling) return;
        this.isMuted = !this.isMuted;
        if (this.micStream) {
            this.micStream.getAudioTracks().forEach((track) => {
                track.enabled = !this.isMuted;
            });
        }
        this.updateMuteUI();
    }

    updateAgentMuteUI() {
        const { agentMuteBtn, agentMuteLabel } = this.els;
        if (agentMuteBtn) {
            agentMuteBtn.classList.toggle('is-muted', this.isAgentMuted);
        }
        if (agentMuteLabel) {
            agentMuteLabel.innerText = this.isAgentMuted ? 'Voz IA off' : 'Voz IA';
        }
    }

    updateSpeakerUI() {
        const { speakerBtn, speakerOnIcon, earpieceIcon, speakerLabel } = this.els;
        if (speakerBtn) {
            speakerBtn.classList.toggle('is-speaker-on', this.isSpeakerOn);
            speakerBtn.title = this.isSpeakerOn ? 'Cambiar a auricular (modo llamada)' : 'Cambiar a altavoz';
        }
        if (speakerOnIcon) speakerOnIcon.style.display = this.isSpeakerOn ? 'inline' : 'none';
        if (earpieceIcon) earpieceIcon.style.display = this.isSpeakerOn ? 'none' : 'inline';
        if (speakerLabel) speakerLabel.innerText = this.isSpeakerOn ? 'Altavoz' : 'Auricular';
    }

    toggleSpeaker() {
        if (!this.isCalling) return;
        this.isSpeakerOn = !this.isSpeakerOn;
        if (window.AndroidBridge && typeof window.AndroidBridge.setCallSpeakerphone === 'function') {
            try {
                this.isSpeakerOn = Boolean(window.AndroidBridge.setCallSpeakerphone(this.isSpeakerOn));
            } catch (e) {}
        }
        this.updateSpeakerUI();
    }

    toggleAgentMute() {
        if (!this.isCalling || !this.ws || this.ws.readyState !== WebSocket.OPEN) return;
        try {
            this.ws.send(JSON.stringify({ type: 'agent_mute' }));
        } catch (e) {}
    }

    cleanupResources() {
        this.stopTimer();
        this.stopAllPlayback();

        if (this.captureNode) {
            try { this.captureNode.disconnect(); } catch (e) {}
            if ('onaudioprocess' in this.captureNode) {
                this.captureNode.onaudioprocess = null;
            }
            this.captureNode = null;
        }
        if (this.mediaSource) {
            try { this.mediaSource.disconnect(); } catch (e) {}
            this.mediaSource = null;
        }
        if (this.captureGain) {
            try { this.captureGain.disconnect(); } catch (e) {}
            this.captureGain = null;
        }
        if (this.playbackGain) {
            try { this.playbackGain.disconnect(); } catch (e) {}
            this.playbackGain = null;
        }
        if (this.playbackCompressor) {
            try { this.playbackCompressor.disconnect(); } catch (e) {}
            this.playbackCompressor = null;
        }
        if (this.workletUrl) {
            try { URL.revokeObjectURL(this.workletUrl); } catch (e) {}
            this.workletUrl = null;
        }
        if (this.micStream) {
            this.micStream.getTracks().forEach((track) => {
                try { track.stop(); } catch (e) {}
            });
            this.micStream = null;
        }
        if (this.audioCtx) {
            try {
                if (this.audioCtx.state !== 'closed') {
                    this.audioCtx.close().catch(() => {});
                }
            } catch (e) {}
            this.audioCtx = null;
        }
    }

    hangup() {
        if (this.isTearingDown) return;
        this.isTearingDown = true;
        this.isCalling = false;
        this.isMuted = false;

        if (this.ws) {
            const socket = this.ws;
            this.ws = null;
            try {
                if (socket.readyState === WebSocket.OPEN || socket.readyState === WebSocket.CONNECTING) {
                    socket.close(1000, 'Call ended by user');
                }
            } catch (e) {}
        }

        this.cleanupResources();
        this.updateMuteUI();
        this.hideOverlay();
        this.setState('idle', '');

        if (typeof acquireWakeLock === 'function') acquireWakeLock(false);
        if (window.AndroidBridge && typeof window.AndroidBridge.releaseCallWakeLock === 'function') {
            try { window.AndroidBridge.releaseCallWakeLock(); } catch (e) {}
        }
        if (typeof scheduleWakeWordRestart === 'function') {
            scheduleWakeWordRestart(1000);
        }
        this.isTearingDown = false;
    }
}

const voiceCallOpenBtn = document.getElementById('voice-call-open-btn');
const voiceCallOverlay = document.getElementById('voice-call-overlay');
const voiceCallMuteBtn = document.getElementById('voice-call-mute-btn');
const voiceCallSpeakerBtn = document.getElementById('voice-call-speaker-btn');
const voiceCallAgentMuteBtn = document.getElementById('voice-call-agent-mute-btn');
const voiceCallHangupBtn = document.getElementById('voice-call-hangup-btn');

const voiceCallClient = new VoiceCallClient({
    overlay: voiceCallOverlay,
    statusPill: document.getElementById('voice-call-status-pill'),
    statusText: document.getElementById('voice-call-status-text'),
    avatar: document.getElementById('voice-call-avatar'),
    timer: document.getElementById('voice-call-timer'),
    subtitle: document.getElementById('voice-call-subtitle'),
    muteBtn: voiceCallMuteBtn,
    micOnIcon: document.getElementById('voice-call-mic-on-icon'),
    micOffIcon: document.getElementById('voice-call-mic-off-icon'),
    muteLabel: document.getElementById('voice-call-mute-label'),
    speakerBtn: voiceCallSpeakerBtn,
    speakerOnIcon: document.getElementById('voice-call-speaker-on-icon'),
    earpieceIcon: document.getElementById('voice-call-earpiece-icon'),
    speakerLabel: document.getElementById('voice-call-speaker-label'),
    agentMuteBtn: voiceCallAgentMuteBtn,
    agentMuteLabel: document.getElementById('voice-call-agent-mute-label')
});
window.voiceCallClient = voiceCallClient;

if (voiceCallOpenBtn) {
    voiceCallOpenBtn.addEventListener('click', () => {
        voiceCallClient.startCall();
    });
}
if (voiceCallMuteBtn) {
    voiceCallMuteBtn.addEventListener('click', () => {
        voiceCallClient.toggleMute();
    });
}
if (voiceCallSpeakerBtn) {
    voiceCallSpeakerBtn.addEventListener('click', () => {
        voiceCallClient.toggleSpeaker();
    });
}
if (voiceCallAgentMuteBtn) {
    voiceCallAgentMuteBtn.addEventListener('click', () => {
        voiceCallClient.toggleAgentMute();
    });
}
if (voiceCallHangupBtn) {
    voiceCallHangupBtn.addEventListener('click', () => {
        voiceCallClient.hangup();
    });
}

// ===== ACCESIBILIDAD DE MODALES (ESCAPE) Y TECLADO VIRTUAL EN MOVIL =====
document.addEventListener('keydown', (e) => {
    if (e.key !== 'Escape') return;
    const extModal = document.getElementById('external-link-modal');
    if (extModal && extModal.classList.contains('active')) {
        extModal.classList.remove('active');
        return;
    }
    const closableModals = [
        chatsModal,
        modelsModal,
        pcsModal,
        extrasModal,
        permissionsModal,
        slashModal,
        localModeModal,
        guideModal
    ];
    for (const m of closableModals) {
        if (m && !m.classList.contains('hidden')) {
            m.classList.add('hidden');
            break;
        }
    }
});

(function setupMobileKeyboardHandling() {
    if (!textInput) return;
    let baselineHeight = window.innerHeight;

    const updateKeyboardState = () => {
        const vvHeight = window.visualViewport ? window.visualViewport.height : window.innerHeight;
        const activeIsText = (document.activeElement === textInput);
        const shrunk = (baselineHeight - vvHeight) > 130;
        const isCompact = activeIsText && (shrunk || window.innerWidth <= 768);
        document.body.classList.toggle('keyboard-open', isCompact);
        if (isCompact) {
            setTimeout(() => scrollChatToBottom(false), 60);
        }
    };

    textInput.addEventListener('focus', () => {
        baselineHeight = Math.max(baselineHeight, window.innerHeight);
        updateKeyboardState();
    });
    textInput.addEventListener('blur', () => {
        setTimeout(() => {
            document.body.classList.remove('keyboard-open');
        }, 120);
    });

    if (window.visualViewport) {
        window.visualViewport.addEventListener('resize', updateKeyboardState);
    }
})();




