(() => {
    const form = document.getElementById('login-form');
    const button = form?.querySelector('button[type="submit"]');
    if (!button) return;

    const label = button.textContent;
    let fallback;
    function restore() {
        clearTimeout(fallback);
        button.disabled = false;
        button.textContent = label;
    }

    form.addEventListener('submit', event => {
        if (event.defaultPrevented) return;
        if (button.disabled) {
            event.preventDefault();
            return;
        }
        button.disabled = true;
        button.textContent = 'Giriş yapılıyor…';
        // Allow retry if navigation was stopped without leaving this page.
        fallback = setTimeout(restore, 15000);
        Promise.resolve().then(() => {
            if (event.defaultPrevented) restore();
        });
    });
    window.addEventListener('pageshow', restore);
})();
