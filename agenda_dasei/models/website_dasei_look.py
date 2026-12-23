# -*- coding: utf-8 -*-
# Copyright 2026 theaterpedia.org
# License LGPL-3.0 or later (http://www.gnu.org/licenses/lgpl).
"""
DAS Ei's look for the standalone consultation page (crearis/controllers/consulting_page.py), HP 2026-12-23.

Tokens read from dasei.eu's live code by CP dasei (crearis-nuxt, branch dasei, faec9f9), as sRGB hex:
logo https://dasei.eu/logo.svg · page white, text black · card = border colour oklch(94% 0 0) ~ #ebebeb ·
primary (DAS Ei yellow) oklch(97% 0.35 81) ~ #ffcb00 · secondary (orange) oklch(70% 0.204 43) ~ #ff670c ·
positive oklch(70% 0.4 150) ~ #00d600 · negative oklch(60% 0.35 30) ~ #ff0000 · text on fills black ·
radius .5rem · Roboto from the site's own stack, no web-font request (the site's font files carry build
hashes; no Google Fonts) · footer from the Impressum page.
For DAS Ei's websites only (domain_code dasei*); every other website keeps crearis's neutral look.
"""

from markupsafe import Markup

from odoo import models


class WebsiteDaseiLook(models.Model):
    _inherit = 'website'

    def _consulting_page_look(self):
        look = super()._consulting_page_look()
        if not (self.domain_code or '').startswith('dasei'):
            return look
        look.update({
            'logo': 'https://dasei.eu/logo.svg', 'logo_alt': 'DAS Ei', 'home': 'https://dasei.eu',
            'bg': '#ffffff', 'card': '#ebebeb', 'text': '#000000', 'heading': '#000000', 'muted': '#555555',
            'ok': '#00d600', 'danger': '#ff0000', 'warn': '#000000', 'btn_text': '#000000',
            'accent': '#ffcb00', 'accent_warn': '#ff670c',
            'font': 'Roboto, ui-sans-serif, system-ui, -apple-system, "Segoe UI", Helvetica, Arial, sans-serif',
            'font_css': '', 'radius': '.5rem',
            'foot': Markup('DAS Ei - Theaterpädagogisches Institut Bayern e.V. · '
                           '<a href="https://dasei.eu/impressum">Impressum</a> · '
                           '<a href="https://dasei.eu/datenschutz">Datenschutz</a>'),
        })
        return look
