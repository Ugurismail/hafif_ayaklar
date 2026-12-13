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

    button.addEventListener('click', async () => {
        if (button.disabled) return;
        if (list.childElementCount) {
            expand(list.hidden);
            return;
        }
        button.disabled = true;
        list.setAttribute('aria-busy', 'true');
        status.textContent = 'Yanıtlar yükleniyor…';
        try {
            const response = await fetch(location.href, {
                mode: 'same-origin',
                headers: {'X-Entry-Section': 'replies', 'X-Requested-With': 'XMLHttpRequest'}
            });
            if (!response.ok || response.headers.get('X-Entry-Section') !== 'replies') {
                throw new Error('Unexpected reply fragment');
            }
            list.innerHTML = await response.text();
            status.textContent = '';
            expand(true);
        } catch {
            status.textContent = 'Yanıtlar yüklenemedi. Tekrar deneyebilirsin.';
            return;
        } finally {
            list.removeAttribute('aria-busy');
            button.disabled = false;
        }
        window.hafifAyaklarRenderMath?.(list);
        list.querySelectorAll('[data-bs-toggle="tooltip"]').forEach(el => bootstrap.Tooltip.getOrCreateInstance(el));
        list.querySelectorAll('[data-bs-toggle="popover"]').forEach(el =>
            bootstrap.Popover.getOrCreateInstance(el, {html: true, container: 'body'}));
        list.querySelectorAll('[id^="word-count-"]').forEach(el => updateWordCount(el.id.slice('word-count-'.length)));
    });
})();
