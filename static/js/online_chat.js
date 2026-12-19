document.addEventListener('DOMContentLoaded', function () {
    const panelEl = document.getElementById('onlineChatPanel');
    const usersEl = document.getElementById('onlineChatUsers');
    const messagesEl = document.getElementById('onlineChatMessages');
    const formEl = document.getElementById('onlineChatForm');
    const inputEl = document.getElementById('onlineChatInput');
    const metaEl = document.getElementById('onlineChatMeta');
    const countEl = document.getElementById('onlineChatCount');

    if (!panelEl || !usersEl || !messagesEl || !formEl || !inputEl || !metaEl || !countEl) {
        return;
    }

    const csrfToken = document.querySelector('meta[name="csrf-token"]')?.getAttribute('content') || '';
    const rosterRefreshMs = 25000;
    const panelStateKey = 'onlineChatPanelOpen';
    const draftStateKey = 'onlineChatDraft';
    const unreadCountKey = 'onlineChatUnreadCount';
    const lastMessageIdKey = 'onlineChatLastMessageId';
    const panel = bootstrap.Offcanvas.getOrCreateInstance(panelEl);

    const state = {
        lastMessageId: Number(localStorage.getItem(lastMessageIdKey) || 0) || null,
        unreadCount: Number(localStorage.getItem(unreadCountKey) || 0) || 0,
        pollTimer: null,
        rosterDue: 0,
        panelOpen: false,
        request: null,
    };

    function escapeHtml(value) {
        return String(value)
            .replace(/&/g, '&amp;')
            .replace(/</g, '&lt;')
            .replace(/>/g, '&gt;')
            .replace(/"/g, '&quot;')
            .replace(/'/g, '&#39;');
    }

    function updateDraftState() {
        const value = inputEl.value.trim();
        if (value) {
            localStorage.setItem(draftStateKey, value);
        } else {
            localStorage.removeItem(draftStateKey);
        }
    }

    function renderUsers(users) {
        if (!users || users.length === 0) {
            usersEl.innerHTML = '<div class="online-chat-empty">Şu an aktif kullanıcı görünmüyor.</div>';
            metaEl.textContent = 'Şu an çevrimiçi kullanıcı görünmüyor.';
            return;
        }

        const otherUsers = users.filter(function (user) {
            return !user.is_self;
        });

        if (otherUsers.length === 0) {
            metaEl.textContent = 'Şu an yalnızsın.';
        } else if (otherUsers.length === 1) {
            metaEl.textContent = '1 başka kullanıcı çevrimiçi.';
        } else {
            metaEl.textContent = otherUsers.length + ' başka kullanıcı çevrimiçi.';
        }

        usersEl.innerHTML = users.map(function (user) {
            const selfSuffix = user.is_self ? ' · sen' : '';
            return `
                <a class="online-chat-user" href="${escapeHtml(user.profile_url)}">
                    <img class="online-chat-user-avatar" src="${escapeHtml(user.avatar_url)}" alt="${escapeHtml(user.username)}">
                    <div class="online-chat-user-meta">
                        <div class="online-chat-user-name">${escapeHtml(user.username)}${selfSuffix}</div>
                        <div class="online-chat-user-time">Son aktif ${escapeHtml(user.last_seen)}</div>
                    </div>
                </a>
            `;
        }).join('');
    }

    function renderMessage(message) {
        const ownClass = message.is_own ? ' online-chat-message-own' : '';
        return `
            <div class="online-chat-message${ownClass}" data-message-id="${message.id}">
                <img class="online-chat-user-avatar" src="${escapeHtml(message.avatar_url)}" alt="${escapeHtml(message.username)}">
                <div class="online-chat-message-bubble">
                    <div class="online-chat-message-head">
                        <span class="online-chat-message-user">${escapeHtml(message.username)}</span>
                        <span class="online-chat-message-time">${escapeHtml(message.created_at)}</span>
                    </div>
                    <div class="online-chat-message-body">${escapeHtml(message.body)}</div>
                </div>
            </div>
        `;
    }

    function setUnreadCount(count) {
        state.unreadCount = Math.max(0, count);
        if (state.unreadCount <= 0) {
            countEl.textContent = '0';
            countEl.style.display = 'none';
            countEl.setAttribute('aria-label', 'Yeni sohbet mesajı yok');
            localStorage.removeItem(unreadCountKey);
            return;
        }
        countEl.textContent = state.unreadCount > 9 ? '9+' : String(state.unreadCount);
        countEl.style.display = 'inline-flex';
        countEl.setAttribute('aria-label', `${state.unreadCount} yeni sohbet mesajı`);
        localStorage.setItem(unreadCountKey, String(state.unreadCount));
    }

    window.hafifAyaklarSetOnlineChatUnreadCount = function (count) {
        if (!state.panelOpen) {
            setUnreadCount(Number(count || 0));
        }
    };

    function rememberLastMessageId(messageId) {
        const numericId = Number(messageId);
        if (!numericId) {
            return;
        }
        state.lastMessageId = numericId;
        localStorage.setItem(lastMessageIdKey, String(numericId));
    }

    function buildMessagesUrl(options) {
        const params = new URLSearchParams();
        if (options.append && state.lastMessageId) {
            params.set('after', state.lastMessageId);
        }
        if (options.markRead) {
            params.set('mark_read', '1');
        }
        if (options.append && Date.now() < state.rosterDue) {
            params.set('roster', '0');
        }
        const query = params.toString();
        return '/online-chat/messages/' + (query ? `?${query}` : '');
    }

    function setMessages(messages, append) {
        if (!messages || messages.length === 0) {
            if (!append && !messagesEl.children.length) {
                messagesEl.innerHTML = '<div class="online-chat-empty">Henüz mesaj yok. İlk mesajı sen yaz.</div>';
            }
            return;
        }

        messagesEl.querySelector('.online-chat-empty')?.remove();
        if (!append) {
            messagesEl.innerHTML = messages.map(renderMessage).join('');
        } else {
            const frag = document.createElement('div');
            frag.innerHTML = messages.filter(message =>
                !messagesEl.querySelector('[data-message-id="' + message.id + '"]')
            ).map(renderMessage).join('');
            while (frag.firstChild) {
                messagesEl.appendChild(frag.firstChild);
            }
        }

        const last = messages[messages.length - 1];
        if (last && last.id) {
            rememberLastMessageId(last.id);
        }
        messagesEl.scrollTop = messagesEl.scrollHeight;
    }

    async function fetchChat(append = false, quiet = false) {
        if (document.hidden || !state.panelOpen || state.request) return;
        const controller = new AbortController();
        state.request = controller;
        const timeout = window.setTimeout(() => controller.abort(), 10000);
        try {
            const url = buildMessagesUrl({ append: append, markRead: state.panelOpen });
            const response = await fetch(url, {
                signal: controller.signal,
                cache: 'no-store',
                headers: {
                    'X-Requested-With': 'XMLHttpRequest'
                }
            });
            if (!response.ok) {
                throw new Error('Online sohbet yüklenemedi.');
            }
            const data = await response.json();
            if (controller.signal.aborted || document.hidden || !state.panelOpen) return;
            if (Array.isArray(data.online_users)) {
                renderUsers(data.online_users);
                state.rosterDue = Date.now() + rosterRefreshMs;
            }
            setMessages(data.messages || [], append);
            setUnreadCount(Number(data.unread_count || 0));
        } catch (error) {
            if (!quiet && !controller.signal.aborted && typeof showToast === 'function') {
                showToast(error.message || 'Online sohbet yüklenemedi.', 'error');
            }
        } finally {
            window.clearTimeout(timeout);
            if (state.request === controller) state.request = null;
        }
    }

    async function submitMessage(event) {
        event.preventDefault();
        const body = inputEl.value.trim();
        if (!body) {
            if (typeof showToast === 'function') {
                showToast('Mesaj boş olamaz.', 'warning');
            }
            return;
        }

        try {
            const formData = new FormData();
            formData.append('body', body);
            const response = await fetch('/online-chat/messages/', {
                method: 'POST',
                headers: {
                    'X-CSRFToken': csrfToken,
                    'X-Requested-With': 'XMLHttpRequest'
                },
                body: formData
            });
            const data = await response.json();
            if (!response.ok) {
                throw new Error(data.error || 'Mesaj gönderilemedi.');
            }
            messagesEl.querySelectorAll('.online-chat-empty').forEach(function (node) {
                node.remove();
            });
            setMessages([data.message], true);
            setUnreadCount(Number(data.unread_count || 0));
            inputEl.value = '';
            localStorage.removeItem(draftStateKey);
        } catch (error) {
            if (typeof showToast === 'function') {
                showToast(error.message || 'Mesaj gönderilemedi.', 'error');
            }
        }
    }

    function pausePolling() {
        window.clearInterval(state.pollTimer);
        state.pollTimer = null;
        state.rosterDue = 0;
        state.request?.abort();
        state.request = null;
    }

    function resumePolling(append) {
        if (document.hidden || !state.panelOpen || state.pollTimer !== null) return;
        fetchChat(append);
        state.pollTimer = window.setInterval(() => fetchChat(true, true), 5000);
    }

    const mobile = () => window.innerWidth < 992;
    const viewport = window.visualViewport;

    function fitChatToViewport() {
        // The on-screen keyboard can shrink and shift the visible area independently of 100dvh.
        if (mobile() && viewport && viewport.scale === 1) {
            panelEl.style.setProperty('--chat-top', viewport.offsetTop + 'px');
            panelEl.style.setProperty('--chat-height', viewport.height + 'px');
        } else {
            panelEl.style.removeProperty('--chat-top');
            panelEl.style.removeProperty('--chat-height');
        }
    }

    panelEl.addEventListener('show.bs.offcanvas', function () {
        fitChatToViewport();
        viewport?.addEventListener('resize', fitChatToViewport);
        viewport?.addEventListener('scroll', fitChatToViewport);
    });

    panelEl.addEventListener('shown.bs.offcanvas', function () {
        state.panelOpen = true;
        document.body.classList.add('online-chat-open');
        if (!mobile()) localStorage.setItem(panelStateKey, '1');
        resumePolling(false);
    });

    panelEl.addEventListener('hidden.bs.offcanvas', function () {
        viewport?.removeEventListener('resize', fitChatToViewport);
        viewport?.removeEventListener('scroll', fitChatToViewport);
        state.panelOpen = false;
        document.body.classList.remove('online-chat-open');
        localStorage.removeItem(panelStateKey);
        pausePolling();
    });

    document.addEventListener('visibilitychange', function () {
        if (document.hidden) pausePolling();
        else resumePolling(Boolean(messagesEl.querySelector('[data-message-id]')));
    });

    formEl.addEventListener('submit', submitMessage);
    inputEl.addEventListener('input', updateDraftState);
    inputEl.addEventListener('keydown', function (event) {
        if (event.key !== 'Enter' || event.shiftKey || event.isComposing) {
            return;
        }
        event.preventDefault();
        formEl.requestSubmit();
    });

    const savedDraft = localStorage.getItem(draftStateKey);
    if (savedDraft) {
        inputEl.value = savedDraft;
    }
    setUnreadCount(state.unreadCount);

    // A full-screen chat must never follow the reader to a new mobile page.
    window.addEventListener('pageshow', function (event) {
        if (event.persisted && mobile() && state.panelOpen) panel.hide();
    });
    if (mobile()) {
        localStorage.removeItem(panelStateKey);
    } else if (localStorage.getItem(panelStateKey) === '1') {
        panel.show();
    }
});
