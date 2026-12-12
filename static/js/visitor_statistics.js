(() => {
    const panel = document.querySelector('.visits[data-snapshot]');
    if (!panel) return;
    const svg = panel.querySelector('svg');
    const number = value => value.toLocaleString('tr-TR');
    const cursor = panel.querySelector('#vs-cursor');
    let busy = false;
    async function refresh() {
        if (busy || document.hidden || !panel.getClientRects().length) return;
        busy = true;
        try {
            const response = await fetch(panel.dataset.snapshot, {credentials: 'same-origin'});
            if (!response.ok) return;
            const live = await response.json();
            if (live.date !== panel.dataset.date) {
                location.reload();
                return;
            }
            document.querySelectorAll('[data-live]').forEach(el => {
                el.textContent = number(live[el.dataset.live]);
            });
        } catch {
            // Keep the last successful timestamp and counts on a network failure.
        } finally {
            busy = false;
        }
    }
    setInterval(refresh, 60000);
    document.addEventListener('visibilitychange', refresh);
    document.getElementById('visitor-trend-tab')?.addEventListener('shown.bs.tab', refresh);
    if (!svg) return;

    const rows = JSON.parse(document.getElementById('visitorChartData').textContent);
    const buttons = panel.querySelectorAll('[data-metric]');
    const last = rows.length - 1;
    const output = panel.querySelector('#vs-value');
    cursor.max = last;
    cursor.value = last;
    cursor.disabled = !last;
    svg.parentElement.hidden = false;
    let metric = 'unique';
    let selectPoint;

    function add(tag, attrs, text) {
        const el = document.createElementNS('http://www.w3.org/2000/svg', tag);
        for (const [key, value] of Object.entries(attrs)) el.setAttribute(key, value);
        if (text) el.textContent = text;
        svg.appendChild(el);
        return el;
    }

    function draw() {
        const width = svg.clientWidth, height = svg.clientHeight;
        if (!width) return;
        const values = rows.map(row => row[metric]);
        const name = panel.querySelector('[aria-pressed=true]').firstChild.textContent.trim();
        const unit = Math.max(1, Math.ceil(Math.max(...values) / 4));
        const left = 16 + 8 * number(4 * unit).length, right = width - 14, bottom = height - 35;
        const x = i => last ? left + i * (right - left) / last : (left + right) / 2;
        const y = value => bottom - value / (unit * 4) * (bottom - 16);
        svg.replaceChildren();
        svg.setAttribute('aria-label', name + ' · Ayrıntılar aşağıdaki tabloda');
        for (let i = 0; i <= 4; i++) {
            const cy = y(i * unit);
            add('line', {x1: left, x2: right, y1: cy, y2: cy, stroke:'currentColor', opacity: .15});
            add('text', {x: left - 10, y: cy + 4, 'text-anchor':'end'}, number(i * unit));
        }
        const steps = Math.min(last, Math.max(1, Math.floor((right - left) / 150)));
        for (let i = 0; i <= steps; i++) {
            const index = steps ? Math.round(i * last / steps) : 0;
            const label = rows[index].label.split(' – ')[0];
            add('text', {x:x(index), y:height - 11, 'text-anchor': !last ? 'middle' :
                i === 0 ? 'start' : i === steps ? 'end' : 'middle'}, label);
        }
        if (last) {
            const points = values.map((value, i) => x(i) + ',' + y(value)).join(' ');
            add('polygon', {points: left + ',' + bottom + ' ' + points + ' ' + right + ',' + bottom,
                            fill:'currentColor', opacity:.09});
            add('polyline', {points, stroke:'currentColor', 'stroke-width':2.5, fill:'none', 'stroke-linejoin':'round'});
        }
        if (last < width / 15) values.forEach((v, i) => add('circle', {cx:x(i), cy:y(v), r:3, fill:'currentColor'}));
        const guide = add('line', {y1:12, y2:bottom, stroke:'currentColor', 'stroke-dasharray':'4 4', opacity:.5});
        const dot = add('circle', {r:6, fill:'currentColor', stroke:'var(--content-background-color)', 'stroke-width':2});
        cursor.style.left = left + 'px';
        cursor.style.width = (right - left) + 'px';
        selectPoint = i => {
            cursor.value = i;
            guide.setAttribute('x1', x(i));
            guide.setAttribute('x2', x(i));
            dot.setAttribute('cx', x(i));
            dot.setAttribute('cy', y(values[i]));
            output.textContent = rows[i].label + ' · ' + name + ' ' + number(values[i]);
            cursor.setAttribute('aria-valuetext', output.textContent);
        };
        selectPoint(+cursor.value);
    }
    cursor.addEventListener('input', () => selectPoint(+cursor.value));
    cursor.addEventListener('pointermove', e => {
        if (e.pointerType === 'mouse' && !e.buttons) selectPoint(Math.round(last * e.offsetX / cursor.clientWidth));
    });
    buttons.forEach(button => button.addEventListener('click', () => {
        metric = button.dataset.metric;
        buttons.forEach(el => el.setAttribute('aria-pressed', String(el === button)));
        draw();
    }));
    new ResizeObserver(draw).observe(svg);
    draw();
})();
