document.addEventListener('DOMContentLoaded', () => {
    document.querySelectorAll('.profile-joke').forEach(button => {
        button.addEventListener('click', () => alert('İNSTAGRAM MI LAN BURASI'));
    });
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
        const date = new Intl.DateTimeFormat('tr-TR', {dateStyle:'full'});
        const time = new Intl.DateTimeFormat('tr-TR', {timeStyle:'medium'});
        const [day, seconds, fraction] = clock.children;
        let last;
        function tick() {
            const now = new Date();
            if (last !== now.getSeconds()) {
                last = now.getSeconds();
                day.textContent = date.format(now);
                seconds.textContent = time.format(now);
            }
            fraction.textContent = '.' + String(Math.floor(now.getMilliseconds()/10)).padStart(2,'0');
            requestAnimationFrame(tick);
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
        function update() {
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
