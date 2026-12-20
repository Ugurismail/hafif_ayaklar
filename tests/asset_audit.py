"""Check local asset references and CSS syntax without a web server or browser."""

import re
from pathlib import Path

import tinycss2


ROOT = Path(__file__).resolve().parents[1]
STATIC = ROOT / 'static'
REFERENCE = re.compile(r"""["'](?:/?static/)?((?:css|js|html)/[\w.-]+\.(?:css|js|html))(?=["'?])""")


def css_errors(rules):
    for rule in rules:
        if rule.type == 'error':
            yield rule
        elif rule.type == 'qualified-rule':
            yield from (d for d in tinycss2.parse_declaration_list(rule.content) if d.type == 'error')
        elif rule.type == 'at-rule' and rule.content and rule.lower_at_keyword in {
            'media', 'supports', 'layer', 'keyframes', 'container',
        }:
            yield from css_errors(tinycss2.parse_rule_list(rule.content))


def main():
    assets = {p.relative_to(STATIC).as_posix(): p
              for kind in ('js', 'css', 'html')
              for p in (STATIC / kind).glob('*.' + kind)}
    references = set()
    failed = False
    for folder in ('core', 'hafifayaklar'):
        for path in (ROOT / folder).rglob('*'):
            if path.suffix in {'.html', '.py'} and not path.name.startswith('test'):
                references.update(REFERENCE.findall(path.read_text(encoding='utf-8')))
    # Include assets loaded by other assets, even if a loader uses only the basename.
    used = set()
    pending = list(references & assets.keys())
    while pending:
        name = pending.pop()
        if name in used:
            continue
        used.add(name)
        text = assets[name].read_text(encoding='utf-8')
        pending.extend(k for k in assets.keys() - used if assets[k].name in text)

    for name in sorted(references - assets.keys()):
        print('Eksik dosya', name)
        failed = True
    for name in sorted(assets.keys() - used):
        print('Statik başvuru bulunamadı, elle kontrol edin', name)
    for name, path in assets.items():
        if path.suffix == '.css':
            for error in css_errors(tinycss2.parse_stylesheet(path.read_text(encoding='utf-8'))):
                print(name, error.source_line, error.message)
                failed = True
    print('Dosya sayısı', len(assets), 'başvuru bulunan', len(used))
    return int(failed)


if __name__ == '__main__':
    raise SystemExit(main())
