(() => {
    'use strict';
    const assets = document.currentScript.dataset;
    const mathUrl = 'https://cdn.jsdelivr.net/npm/mathjax@3/es5/tex-mml-chtml.js';
    let diagrams;
    let math;
    let queue = Promise.resolve();

    function load(url) {
        return new Promise((resolve, reject) => {
            const script = document.createElement('script');
            script.onload = resolve;
            script.onerror = reject;
            script.src = url;
            document.head.appendChild(script);
        });
    }

    function loadStyles() {
        return new Promise((resolve, reject) => {
            const link = document.createElement('link');
            link.rel = 'stylesheet';
            link.href = assets.styles;
            link.onload = resolve;
            link.onerror = () => {
                link.remove();
                reject(new Error('Diagram styles unavailable'));
            };
            document.head.appendChild(link);
        });
    }

    // The fragment contains only the two static Bootstrap dialogs, never user content.
    async function fetchDialogs() {
        const response = await fetch(assets.modals, {mode: 'same-origin', redirect: 'error'});
        if (!response.ok) throw new Error('Diagram dialogs unavailable');
        const template = document.createElement('template');
        template.innerHTML = await response.text();
        const [editor, viewer] = template.content.children;
        if (editor?.id !== 'diagramEditorModal' || viewer?.id !== 'diagramViewerModal') {
            throw new Error('Unexpected diagram dialogs');
        }
        return template.content;
    }

    let styles;
    let retries = 0;
    function getDiagrams() {
        if (!diagrams) {
            styles ??= loadStyles().catch(error => {
                styles = null;
                throw error;
            });
            // A failed module import can remain cached for this document.
            const url = new URL(assets.diagram, location.href);
            if (retries) url.searchParams.set('retry', retries);
            diagrams = Promise.all([import(url.href), fetchDialogs(), styles])
                .then(([module, dialogs]) => {
                    document.body.appendChild(dialogs);
                    return module.setupDiagrams();
                }).catch(error => {
                    retries += 1;
                    diagrams = null;
                    throw error;
                });
        }
        return diagrams;
    }

    function injectToolbarButtons() {
        const textareas = Array.from(document.querySelectorAll('textarea[name="answer_text"], textarea[id$="answer_text"]'));
        textareas.forEach((textarea) => {
            if (textarea.dataset.diagramEnabled === '1') return;
            textarea.dataset.diagramEnabled = '1';
            const form = textarea.closest('form');
            if (!form) return;

            let toolbar = form.querySelector('.btn-toolbar');
            if (!toolbar) {
                toolbar = document.createElement('div');
                toolbar.className = 'btn-toolbar mb-2';
                toolbar.setAttribute('role', 'toolbar');
                textarea.parentNode.insertBefore(toolbar, textarea);
            }

            const button = document.createElement('button');
            button.type = 'button';
            button.className = 'btn btn-sm btn-outline-theme-secondary me-2 diagram-entry-button';
            button.title = 'Diyagram ekle';
            button.innerHTML = '<i class="bi bi-diagram-3" aria-hidden="true"></i> Diyagram';
            button.addEventListener('click', async () => {
                button.disabled = true;
                try {
                    const editor = await getDiagrams();
                    editor.openEditor(textarea);
                } catch {
                    window.showToast('Diyagram editörü yüklenemedi. Tekrar deneyebilirsin.', 'error');
                } finally {
                    button.disabled = false;
                }
            });

            const imageButton = toolbar.querySelector('.insert-image-btn');
            if (imageButton) imageButton.insertAdjacentElement('afterend', button);
            else toolbar.appendChild(button);
        });
    }

    function needsMath(root) {
        if (root.querySelector('math')) return true;
        const walker = document.createTreeWalker(root, NodeFilter.SHOW_TEXT);
        for (let node = walker.nextNode(); node; node = walker.nextNode()) {
            if (node.data.includes('$') && !node.parentElement.closest('script,noscript,style,textarea,pre,code')) {
                return true;
            }
        }
        return false;
    }

    function loadMath() {
        window.MathJax = {
            tex: {inlineMath: [['$', '$']], displayMath: [['$$', '$$']], processEscapes: true},
            options: {skipHtmlTags: ['script', 'noscript', 'style', 'textarea', 'pre', 'code']},
            startup: {typeset: false}
        };
        return load(mathUrl).then(() => window.MathJax.startup.promise).catch(error => {
            math = null;
            throw error;
        });
    }

    // Also called for previews and entries inserted after the first render.
    function renderContent(root = document.body) {
        if (root.querySelector('.answer-diagram')) {
            getDiagrams().then(editor => {
                if (root.isConnected) editor.render(root);
            }).catch(() => { /* The published SVG stays readable when offline. */ });
        }
        if (!needsMath(root)) return;
        queue = queue.then(async () => {
            if (!root.isConnected || !needsMath(root)) return;
            if (!math) math = loadMath();
            await math;
            if (root.isConnected) await window.MathJax.typesetPromise([root]);
        }).catch(() => { /* Keep the original text if the CDN is unavailable. */ });
    }

    window.hafifAyaklarRenderMath = renderContent;
    injectToolbarButtons();
    const params = new URLSearchParams(location.search);
    if ((params.has('edit_diagram') || params.has('diagram_position')) && document.querySelector('.diagram-entry-button')) {
        getDiagrams().catch(() => window.showToast('Diyagram editörü yüklenemedi.', 'error'));
    }
    renderContent();
})();
