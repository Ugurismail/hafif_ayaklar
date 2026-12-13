/* Navbar counters must initialize even when the page has no search form. */
document.addEventListener('DOMContentLoaded', function () {
    if (!document.getElementById('notification-badge') && !document.getElementById('message-badge')) return;
    let inFlight = false;
    let lastStarted = 0;
    const user = document.getElementById('mainNavbar')?.dataset?.statusUser;
    const name = 'hafif-navbar-' + user;
    let channel;
    let timer;
    if (user && window.BroadcastChannel) {
        try {
            channel = new BroadcastChannel(name);
            channel.onmessage = ({data}) => {
                if (document.hidden || inFlight) return;
                display(data);
                // Next fallback poll is due 15 seconds after the shared update.
                clearInterval(timer);
                timer = setInterval(refresh, 15000);
            };
        } catch { /* Poll independently where sharing is unavailable. */ }
    }

    function updateBadge(id, count) {
        const badge = document.getElementById(id);
        const value = Number(count);
        if (!badge || !Number.isFinite(value) || value < 0) return;
        badge.textContent = value > 99 ? '99+' : String(value);
        badge.style.display = value > 0 ? 'inline-block' : 'none';
    }

    function display(data) {
        updateBadge('notification-badge', data.notification_count);
        updateBadge('message-badge', data.message_count);
        window.hafifAyaklarSetOnlineChatUnreadCount?.(data.online_chat_count);
    }

    async function refresh() {
        if (document.hidden || inFlight || Date.now() - lastStarted < 1000) return;
        inFlight = true;
        lastStarted = Date.now();
        try {
            if (channel && window.navigator?.locks) {
                await window.navigator.locks.request(name, {ifAvailable: true}, lock => {
                    if (lock && !document.hidden) return fetchStatus();
                });
            } else {
                await fetchStatus();
            }
        } catch {
            channel?.close();
            channel = null;
            await fetchStatus();
        } finally {
            inFlight = false;
        }
    }

    async function fetchStatus() {
        const controller = new AbortController();
        const timeout = setTimeout(() => controller.abort(), 10000);
        try {
            const response = await fetch('/navbar/status/', {
                cache: 'no-store',
                signal: controller.signal,
                headers: { 'X-Requested-With': 'XMLHttpRequest' },
            });
            if (!response.ok || !(response.headers.get('content-type') || '').includes('application/json')) return;
            const owner = response.headers.get('X-Status-User');
            if (user && owner && owner !== user) return;
            const data = await response.json();
            display(data);
            if (owner === user) channel?.postMessage(data);
        } catch (error) {
            // Keep the server-rendered count on network failures and retry later.
        } finally {
            clearTimeout(timeout);
        }
    }

    refresh();
    timer = setInterval(refresh, 15000);
    document.addEventListener('visibilitychange', refresh);
    window.addEventListener('focus', refresh);
    window.addEventListener('pageshow', refresh);
});
