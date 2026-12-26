document.addEventListener('DOMContentLoaded', () => {
    const form = document.getElementById('appearance-form');
    const theme = form.querySelector('#theme_select');
    const inputs = [...form.querySelectorAll('input[type=color], #font_size, #font_family')];
    const initial = Object.fromEntries(inputs.map(input => [input.name, input.value]));
    const normalize = v => String(v).replace(/\+/g, ' ').toLowerCase();
    const savedTheme = Object.keys(THEMES).find(key =>
        Object.entries(THEMES[key]).every(([field, value]) =>
            !(field in initial) || normalize(initial[field]) === normalize(value)
        )
    ) || '';

    theme.value = savedTheme;
    function preview() {
        for (const input of inputs) {
            updateColor(toCssVarName(input.name), normalizeCssVarValue(input.name, input.value));
        }
        ensurePreviewFontLoaded(form.elements.font_family.value);
    }
    theme.addEventListener('change', () => {
        const values = theme.value === '' ? initial : THEMES[theme.value];
        if (values) {
            for (const input of inputs) {
                // Older palettes do not define a separate answer-card background.
                const value = input.name === 'yanit_card'
                    ? values.yanit_card ?? values.content_background_color
                    : values[input.name];
                if (value == null) continue;
                if (input.tagName === 'SELECT') {
                    const option = [...input.options].find(o => normalize(o.value) === normalize(value));
                    if (option) input.value = option.value;
                } else input.value = value;
            }
        }
        preview();
    });
    for (const input of inputs) {
        input.addEventListener('input', () => {
            theme.value = '';
            preview();
        });
    }
    preview();
});
