// static/js/link_existing_question.js
document.addEventListener('DOMContentLoaded', function () {
    const modal = document.getElementById('linkExistingQuestionModal');
    const searchInput = document.getElementById('link-question-search-input');
    const resultsDiv = document.getElementById('link-question-search-results');
    const noResultsDiv = document.getElementById('link-question-no-results');

    if (!modal || !searchInput || !resultsDiv || !noResultsDiv) return;

    // Get question slug from data attribute or URL
    const questionSlug = modal.dataset.questionSlug ||
        window.location.pathname.split('/').filter(p => p).slice(-1)[0];

    // Get question ID for search API
    const questionId = modal.dataset.questionId ||
        document.getElementById('answer_form_question_id')?.value ||
        '';

    if (!questionSlug) {
        console.error('Question slug not found');
        return;
    }

    let searchTimeout;
    let pendingSearch;
    let saving = false;
    const hint = noResultsDiv.textContent;
    let selectedIndex = -1;

    // Keyboard navigation
    searchInput.addEventListener('keydown', function (e) {
        const items = resultsDiv.querySelectorAll('.list-group-item');

        if (e.key === 'ArrowDown') {
            e.preventDefault();
            selectedIndex = Math.min(selectedIndex + 1, items.length - 1);
            updateSelection(items);
        } else if (e.key === 'ArrowUp') {
            e.preventDefault();
            selectedIndex = Math.max(selectedIndex - 1, -1);
            updateSelection(items);
        } else if (e.key === 'Enter' && selectedIndex >= 0 && items[selectedIndex]) {
            e.preventDefault();
            items[selectedIndex].click();
        }
    });

    function updateSelection(items) {
        items.forEach((item, index) => {
            if (index === selectedIndex) {
                item.classList.add('active');
                item.scrollIntoView({ block: 'nearest' });
            } else {
                item.classList.remove('active');
            }
        });
    }

    function clearSearch() {
        clearTimeout(searchTimeout);
        pendingSearch?.abort();
        selectedIndex = -1;
        resultsDiv.replaceChildren();
        noResultsDiv.textContent = hint;
    }

    modal.addEventListener('shown.bs.modal', () => searchInput.focus());
    searchInput.addEventListener('input', () => {
        clearSearch();
        const query = searchInput.value.trim();
        if (query.length < 2) return;
        noResultsDiv.textContent = 'Aranıyor…';
        searchTimeout = setTimeout(async () => {
            const controller = pendingSearch = new AbortController();
            try {
                const params = new URLSearchParams({q: query, parent_id: questionId});
                const response = await fetch('/search-questions-for-linking/?' + params, {
                    signal: controller.signal,
                    headers: { 'X-Requested-With': 'XMLHttpRequest' }
                });
                if (!response.ok) throw new Error('search');
                const {results} = await response.json();
                if (controller.signal.aborted) return;
                noResultsDiv.textContent = results.length ? 'Bağlamak için bir üst başlık seç.' : 'Eşleşen başlık yok.';
                for (const item of results) {
                    const button = document.createElement('button');
                    button.type = 'button';
                    button.className = 'list-group-item list-group-item-action';
                    const title = document.createElement('span');
                    title.textContent = item.text;
                    const meta = document.createElement('small');
                    meta.textContent = item.answer_count + ' yanıt';
                    button.append(title, meta);
                    button.addEventListener('click', () => linkQuestion(item.id));
                    resultsDiv.appendChild(button);
                }
            } catch (error) {
                if (!controller.signal.aborted) noResultsDiv.textContent = 'Arama yapılamadı. Tekrar deneyin.';
            }
        }, 250);
    });

    function linkQuestion(subquestionId) {
        if (saving) return;
        // Get CSRF token
        const csrfElement = document.querySelector('[name=csrfmiddlewaretoken]');
        if (!csrfElement) {
            console.error('CSRF token not found');
            showMessage('Güvenlik hatası: Sayfayı yenileyin', 'danger');
            return;
        }
        const csrftoken = csrfElement.value;
        saving = true;

        fetch(`/${questionSlug}/add-as-subquestion/`, {
            method: 'POST',
            headers: {
                'Content-Type': 'application/x-www-form-urlencoded',
                'X-CSRFToken': csrftoken,
                'X-Requested-With': 'XMLHttpRequest'
            },
            body: `subquestion_id=${subquestionId}`
        })
            .then(r => r.json())
            .then(data => {
                if (data.success) {
                    // Show success message
                    showMessage(data.message, 'success');
                    // Close modal
                    const modalInstance = bootstrap.Modal.getInstance(modal);
                    modalInstance?.hide();
                    // Clear search
                    searchInput.value = '';
                    resultsDiv.innerHTML = '';
                    // Reload page to show new subquestion
                    setTimeout(() => location.reload(), 1000);
                } else {
                    saving = false;
                    showMessage(data.error || 'Bir hata oluştu', 'danger');
                }
            })
            .catch(err => {
                saving = false;
                console.error('Bağlama hatası:', err);
                showMessage('Bağlantı eklenirken bir hata oluştu', 'danger');
            });
    }

    // Show message helper
    function showMessage(message, type) {
        const alertDiv = document.createElement('div');
        alertDiv.className = `alert alert-${type} alert-dismissible fade show position-fixed`;
        alertDiv.style.cssText = 'top: 80px; right: 20px; z-index: 9999; min-width: 300px;';
        alertDiv.textContent = String(message);
        const closeBtn = document.createElement('button');
        closeBtn.type = 'button';
        closeBtn.className = 'btn-close';
        closeBtn.setAttribute('data-bs-dismiss', 'alert');
        alertDiv.appendChild(closeBtn);
        document.body.appendChild(alertDiv);
        setTimeout(() => alertDiv.remove(), 5000);
    }

    // Clear search when modal is closed
    modal.addEventListener('hidden.bs.modal', function () {
        searchInput.value = '';
        clearSearch();
    });
});

// Ask for confirmation inside the active dialog to avoid stacking modal backdrops.
document.addEventListener('DOMContentLoaded', () => {
    for (const dialog of document.querySelectorAll('#parentQuestionsModal, #unlinkParentsModal')) {
        const panel = dialog.querySelector('.topic-confirm');
        const body = dialog.querySelector('.modal-body');
        const confirm = panel.querySelector('[data-confirm]');
        const cancel = panel.querySelector('[data-cancel]');
        const message = panel.querySelector('p');
        let selected;
        function restore() {
            body.hidden = false;
            panel.hidden = true;
            if (dialog.classList.contains('show')) selected?.focus();
            selected = null;
        }
        dialog.addEventListener('click', event => {
            const trigger = event.target.closest('[data-unlink-url]');
            if (!trigger) return;
            event.preventDefault();
            selected = trigger;
            message.textContent = '“' + trigger.dataset.parentTitle + '” ile bağlantı kaldırılsın mı? İki başlık da kalacak.';
            body.hidden = true;
            panel.hidden = false;
            cancel.focus();
        });
        cancel.addEventListener('click', restore);
        dialog.addEventListener('hidden.bs.modal', restore);
        confirm.addEventListener('click', async () => {
            if (!selected || confirm.disabled) return;
            const trigger = selected;
            confirm.disabled = cancel.disabled = true;
            try {
                const response = await fetch(trigger.dataset.unlinkUrl, {
                    method: 'POST',
                    headers: {'X-CSRFToken': document.querySelector('meta[name="csrf-token"]').content}
                });
                const data = await response.json();
                if (data.success) location.reload();
                else if (selected === trigger) message.textContent = data.error || 'Bağlantı kaldırılamadı.';
            } catch (error) {
                if (selected === trigger) message.textContent = 'Bağlantı kaldırılamadı. Tekrar deneyin.';
            } finally {
                confirm.disabled = cancel.disabled = false;
            }
        });
    }
});
