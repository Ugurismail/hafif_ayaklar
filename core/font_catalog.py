"""Additional Google Fonts families verified for Turkish glyph coverage."""

ADDITIONAL_FONT_FAMILIES = {
    'serif': ('Literata', 'Alegreya', 'Andada Pro', 'Bitter', 'Gentium Book Plus',
              'Brygada 1918', 'Domine', 'Faustina', 'Hepta Slab', 'IBM Plex Serif',
              'Newsreader', 'Petrona', 'Roboto Serif', 'STIX Two Text',
              'Aleo', 'Besley', 'Gelasio', 'Kreon', 'Yrsa'),
    'sans': ('Atkinson Hyperlegible Next', 'Barlow', 'Cabin', 'Figtree', 'Geologica',
             'IBM Plex Sans', 'Manrope', 'Mulish', 'Outfit', 'Public Sans', 'Sora',
             'Space Grotesk', 'Ubuntu', 'Urbanist', 'Bricolage Grotesque', 'Commissioner', 'Fira Sans',
             'Instrument Sans', 'Onest', 'Plus Jakarta Sans', 'Red Hat Text'),
    'mono': ('IBM Plex Mono', 'Inconsolata', 'Recursive', 'Roboto Mono', 'Space Mono',
             'Cousine', 'Fira Mono', 'Red Hat Mono', 'Victor Mono'),
    'display': ('Bodoni Moda', 'Cinzel', 'Fraunces', 'Unbounded',
                'Comfortaa', 'DM Serif Text', 'Yeseva One'),
    'handwriting': ('Bad Script', 'Marck Script', 'Pangolin', 'Caveat Brush', 'Mali'),
}


def additional_font_options():
    return {category: [(name.replace(' ', '+'), name) for name in names]
            for category, names in ADDITIONAL_FONT_FAMILIES.items()}
