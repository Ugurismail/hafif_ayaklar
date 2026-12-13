(() => {
    'use strict';
    const button = document.getElementById('show-all-answers');
    const list = document.getElementById('all-answers');
    const status = document.getElementById('answers-status');
    if (!button || !list) return;

    function expand(open) {
        list.hidden = !open;
        button.setAttribute('aria-expanded', String(open));
        button.classList.toggle('btn-theme-primary', !open);
        button.classList.toggle('btn-theme-secondary', open);
        button.textContent = open ? 'Tüm yanıtları gizle' : 'Tüm yanıtları göster';
    }

    let cursor = 'start';
    let loading = false;
    let failed = false;

    function enhanceBatch(batch) {
        window.hafifAyaklarRenderMath?.(batch);
        if (!window.bootstrap) return;
        batch.querySelectorAll('[data-bs-toggle="tooltip"]').forEach(el => bootstrap.Tooltip.getOrCreateInstance(el));
        batch.querySelectorAll('[data-bs-toggle="popover"]').forEach(el =>
            bootstrap.Popover.getOrCreateInstance(el, {html: true, container: 'body'}));
    }

    async function loadReplies() {
        if (loading || !cursor) return;
        loading = true;
        failed = false;
        button.disabled = !list.childElementCount;
        list.setAttribute('aria-busy', 'true');
        status.textContent = 'Yanıtlar yükleniyor…';
        try {
            do {
                const response = await fetch(location.href, {
                    mode: 'same-origin',
                    headers: {
                        'X-Entry-Section': 'replies',
                        'X-Entry-Cursor': cursor,
                        'X-Requested-With': 'XMLHttpRequest'
                    }
                });
                const next = response.headers.get('X-Entry-Next');
                if (!response.ok || response.headers.get('X-Entry-Section') !== 'replies' || next === cursor) {
                    throw new Error('Unexpected reply fragment');
                }
                const batch = document.createElement('div');
                batch.innerHTML = await response.text();
                const first = !list.childElementCount;
                list.appendChild(batch);
                cursor = next;
                if (first) {
                    expand(true);
                    button.disabled = false;
                }
                enhanceBatch(batch);
            } while (cursor && !list.hidden);
            status.textContent = '';
        } catch {
            failed = true;
            status.textContent = 'Yanıtlar yüklenemedi. Tekrar deneyebilirsin.';
            button.textContent = 'Yeniden dene';
        } finally {
            list.removeAttribute('aria-busy');
            button.disabled = false;
            loading = false;
        }
    }

    button.addEventListener('click', () => {
        if (button.disabled) return;
        if (list.childElementCount) {
            expand(failed || list.hidden);
            if (list.hidden) return;
        }
        return loadReplies();
    });
})();
