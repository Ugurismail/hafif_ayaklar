(() => {
    'use strict';
    const diagramUrl = document.currentScript.dataset.diagram;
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
        if (!diagrams && root.querySelector('.answer-diagram, textarea[name="answer_text"], textarea[id$="answer_text"]')) {
            diagrams = load(diagramUrl).catch(() => { diagrams = null; });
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
    renderContent();
})();
