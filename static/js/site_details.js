document.addEventListener('DOMContentLoaded', () => {
    // Only ordinary in-site navigation opts in. Direct links, browser
    // refreshes, guests and browsers without fetch retain the complete feed.
    const home = document.querySelector('#mainNavbar[data-status-user] .navbar-brand');
    if (home && window.fetch && window.AbortController) {
        home.addEventListener('click', event => {
            if (event.defaultPrevented || event.button || event.ctrlKey || event.metaKey ||
                event.altKey || event.shiftKey) return;
            const url = new URL(home.href);
            url.searchParams.set('quick_home', '1');
            event.preventDefault();
            location.assign(url);
        });
    }

    const banner = document.querySelector('.profile-notice');
    if (banner) {
        let timeout;
        const hide = () => { banner.hidden = true; };
        document.getElementById('mainContent').append(banner);
        banner.querySelector('button').addEventListener('click', hide);
        document.addEventListener('keydown', e => {
            if (e.key === 'Escape') hide();
        });
        document.querySelectorAll('.profile-joke').forEach(button => {
            button.addEventListener('click', () => {
                clearTimeout(timeout);
                banner.hidden = false;
                banner.querySelector('[role=status]').textContent = 'İNSTAGRAM MI LAN BURASI';
                timeout = setTimeout(hide, 3600);
            });
        });
    }

    const search = document.getElementById('answersSearchInput');
    const results = document.getElementById('profileEntries');
    if (search && results) {
        const error = document.getElementById('entriesError');
        let timer, pending;
        function resultsUrl(page) {
            const url = new URL(location.pathname, location.origin);
            url.searchParams.set('tab', 'girdiler');
            if (search.value.trim()) url.searchParams.set('entry_q', search.value.trim());
            if (page) url.searchParams.set('answer_page', page);
            return url;
        }
        results.addEventListener('change', event => {
            if (event.target.id === 'answerPageSelect') location.assign(resultsUrl(event.target.value));
        });
        search.addEventListener('input', () => {
            clearTimeout(timer);
            pending?.abort();
            error.hidden = true;
            results.setAttribute('aria-busy', 'true');
            timer = setTimeout(async () => {
                const url = resultsUrl();
                const request = new AbortController();
                pending = request;
                try {
                    const fragment = new URL(url);
                    fragment.searchParams.set('entries_only', '1');
                    const response = await fetch(fragment, {signal:request.signal, redirect:'error'});
                    if (!response.ok) throw Error();
                    const html = await response.text();
                    if (request.signal.aborted) return;
                    const template = document.createElement('template');
                    template.innerHTML = html;
                    const cards = template.content.querySelector('#answersList');
                    if (!cards) throw Error();
                    document.querySelector('#girdiler .entries-heading small').textContent = cards.dataset.total;
                    results.replaceChildren(template.content);
                    window.hafifAyaklarRenderMath?.(results);
                    history.replaceState(history.state, '', url);
                } catch {
                    if (!request.signal.aborted) error.hidden = false;
                } finally {
                    if (!request.signal.aborted) results.removeAttribute('aria-busy');
                }
            }, 250);
        });
    }
    if (document.querySelector('[data-own-profile]') &&
        ['#profilePhotoModal', '#downloadEntriesModal'].includes(location.hash)) {
        const modal = document.getElementById(location.hash.slice(1));
        if (modal && window.bootstrap) {
            history.replaceState(history.state, '', location.pathname + location.search);
            bootstrap.Modal.getOrCreateInstance(modal).show();
        }
    }
    const notice = document.querySelector('[data-starting-notice]');
    if (notice) {
        const key = 'ha.starting.notice.' + notice.dataset.startingNotice;
        const form = document.getElementById('questionForm');
        try { notice.hidden = localStorage.getItem(key) === '1'; } catch {}
        form.hidden = !notice.hidden;
        notice.querySelector('button').addEventListener('click', () => {
            try { localStorage.setItem(key, '1'); } catch {}
            notice.hidden = true;
            form.hidden = false;
            form.querySelector('[name=question_text]')?.focus();
        });
    }
    const clock = document.getElementById('site-clock');
    if (clock) {
        const date = new Intl.DateTimeFormat('tr-TR', {day:'numeric',month:'long',year:'numeric',weekday:'long'});
        const time = new Intl.DateTimeFormat('tr-TR', {timeStyle:'medium'});
        const [day, seconds] = clock.children;
        function tick() {
            const now = new Date();
            const label = date.format(now);
            if (day.textContent !== label) day.textContent = label;
            seconds.textContent = time.format(now);
            clock.dateTime = now.toISOString();
            setTimeout(tick, 1000 - now.getMilliseconds());
        }
        tick();
    }
    document.querySelectorAll('.reply-composer').forEach(installEditor);
    function installEditor(form) {
        const text = form.querySelector('textarea[name="answer_text"]');
        if (!text) return;

        const head = document.createElement('div');
        head.className = 'pen-head';
        head.innerHTML = '<span></span><button type="button" aria-pressed="false"><i class="bi bi-arrows-angle-expand"></i> Odaklan</button>';
        form.prepend(head);
        const count = head.querySelector('span');
        // Keep the controls in place when focus moves to preview or save.
        text.addEventListener('focus', () => text.classList.add('writing'), {once:true});
        function update() {
            if (text.value.trim()) text.classList.add('writing');
            const words = text.value.trim().split(/\s+/u).filter(Boolean).length;
            count.textContent = words + ' kelime · ' + Math.ceil(words / 220) + ' dk okuma';
        }
        text.addEventListener('input', update);
        update();
        const button = head.querySelector('button');
        const marker = document.createComment('reply position');
        function focus(on) {
            if (form.classList.contains('focused-editor') === on) return;
            if (on) {
                form.before(marker);
                document.getElementById('mainContent').append(form);
            } else {
                marker.replaceWith(form);
                button.focus({preventScroll:true});
            }
            document.body.classList.toggle('pen-focus',on);
            button.setAttribute('aria-pressed',String(on));
            button.lastChild.textContent = on ? ' Geri dön' : ' Odaklan';
            form.classList.toggle('focused-editor', on);
            if (on) text.focus();
        }
        button.addEventListener('click', () => focus(!document.body.classList.contains('pen-focus')));
        document.addEventListener('keydown', e => {
            if (e.key === 'Escape' && !document.querySelector('.modal.show,dialog[open]')) focus(false);
        });
    }
});
