// Okuma (Read More) İşlevi
const readMoreTimeoutMs = 10000;

function setReadMoreState(summary, fullText, link, expanded) {
    summary.style.display = expanded ? 'none' : 'block';
    fullText.style.display = expanded ? 'block' : 'none';
    link.textContent = expanded ? 'Daha az göster' : 'Tümünü Göster';
    link.classList.remove('read-more-error');
    link.removeAttribute('title');
    link.setAttribute('aria-expanded', expanded ? 'true' : 'false');
}

function fetchExpandedAnswer(url) {
    const controller = new AbortController();
    const timeoutId = window.setTimeout(function() {
        controller.abort();
    }, readMoreTimeoutMs);

    return fetch(url, {
        credentials: 'same-origin',
        headers: {
            'Accept': 'application/json',
            'X-Requested-With': 'XMLHttpRequest'
        },
        signal: controller.signal
    }).finally(function() {
        window.clearTimeout(timeoutId);
    });
}

function initLoadedAnswerContent(fullText) {
    if (typeof bootstrap !== 'undefined') {
        fullText.querySelectorAll('[data-bs-toggle="tooltip"]').forEach(function(element) {
            new bootstrap.Tooltip(element, { container: 'body' });
        });
        fullText.querySelectorAll('[data-bs-toggle="popover"]').forEach(function(element) {
            new bootstrap.Popover(element, {
                container: 'body',
                html: true,
                trigger: element.getAttribute('data-bs-trigger') || 'hover focus'
            });
        });
    }
    if (typeof window.hafifAyaklarRenderMath === 'function') {
        window.hafifAyaklarRenderMath(fullText);
    }
}

document.addEventListener('click', function(event) {
    const link = event.target.closest('a.read-more[data-content-url]');
    if (!link || event.defaultPrevented || event.button || event.ctrlKey || event.metaKey ||
        event.shiftKey || event.altKey || !window.fetch || !window.AbortController) return;
    const answerId = link.getAttribute('data-answer-id');
    const summary = document.getElementById('answer-summary-' + answerId);
    const fullText = document.getElementById('answer-full-' + answerId);
    if (!summary || !fullText) return;
    event.preventDefault();

    if (summary.style.display === 'none') {
        setReadMoreState(summary, fullText, link, false);
        return;
    }

    if (fullText.dataset.loaded === 'true') {
        setReadMoreState(summary, fullText, link, true);
        return;
    }
    if (link.dataset.loading === 'true') return;

    link.dataset.loading = 'true';
    link.setAttribute('aria-busy', 'true');
    link.classList.remove('read-more-error');
    link.removeAttribute('title');
    link.textContent = 'Yükleniyor...';

    fetchExpandedAnswer(link.dataset.contentUrl)
        .then(function(response) {
            const contentType = response.headers.get('content-type') || '';
            if (!response.ok || !contentType.includes('application/json')) {
                throw new Error('Yanıt içeriği alınamadı.');
            }
            return response.json();
        })
        .then(function(data) {
            if (!data || typeof data.html !== 'string') {
                throw new Error('Geçersiz yanıt içeriği.');
            }
            if (!link.isConnected) return;
            fullText.innerHTML = data.html;
            fullText.dataset.loaded = 'true';
            setReadMoreState(summary, fullText, link, true);
            initLoadedAnswerContent(fullText);
        })
        .catch(function(error) {
            const message = error && error.name === 'AbortError'
                ? 'Yükleme gecikti · tekrar dene'
                : 'Yüklenemedi · tekrar dene';
            link.textContent = message;
            link.classList.add('read-more-error');
            link.setAttribute('title', 'Tam içeriği yeniden yüklemek için tıkla');
            summary.style.display = 'block';
            fullText.style.display = 'none';
        })
        .finally(function() {
            delete link.dataset.loading;
            link.removeAttribute('aria-busy');
        });
});
