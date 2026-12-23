# -*- coding: utf-8 -*-
# Copyright 2026 crearis.io
# License LGPL-3.0 or later (http://www.gnu.org/licenses/lgpl).
"""
Consultation links on a host that reaches Odoo (HP 2026-12-23; Q-Q3 of 2026-11-30).

get_confirm_url / get_cancel_url (calendar_event.py) built the links on web.base.url
(https://my.theaterpedia.org), which does not pass /consulting/ to Odoo: the customer landed on a
452-byte website error page. Now the link uses the domain of the booking's own website
(consulting_data.domain_code -> website.domain), else the first website of the same company that has a
domain, else web.base.url as before. For DAS Ei: einstiege / grundlagen / aufbau / service.dasei.eu.
The page behind the link: controllers/consulting_page.py.
"""

from odoo import models


class CalendarEventConsultingLinks(models.Model):
    _inherit = 'calendar.event'

    def _consulting_link_base(self):
        self.ensure_one()
        Website = self.env['website'].sudo()
        data = self.consulting_data if isinstance(self.consulting_data, dict) else {}
        website = Website.search([('domain_code', '=', data.get('domain_code') or '')], limit=1) \
            if data.get('domain_code') else Website
        base = website.domain if website else ''
        if website and not base:
            base = Website.search([('company_id', '=', website.company_id.id), ('domain', '!=', False)],
                                  order='id', limit=1).domain
        if base:
            base = base.rstrip('/')
            return base if base.startswith('http') else 'https://' + base
        return self.env['ir.config_parameter'].sudo().get_param('web.base.url')

    def get_confirm_url(self):
        self.ensure_one()
        if not self.consulting_token:
            return ''
        return '%s/consulting/confirm/%s' % (self._consulting_link_base(), self.consulting_token)

    def get_cancel_url(self):
        self.ensure_one()
        if not self.consulting_token:
            return ''
        return '%s/consulting/cancel/%s' % (self._consulting_link_base(), self.consulting_token)


class WebsiteConsultingLook(models.Model):
    """The look of the standalone consultation page (controllers/consulting_page.py). Neutral here;
    a tenant's module overrides _consulting_page_look() for its websites (DAS Ei: agenda_dasei)."""
    _inherit = 'website'

    def _consulting_page_look(self):
        from markupsafe import escape
        company = self.company_id.sudo()
        return {
            'logo': '', 'logo_alt': self.name or '', 'home': '',
            'bg': '#f4f4f2', 'card': '#ffffff', 'text': '#222222', 'heading': '#222222', 'muted': '#888888',
            'ok': '#27ae60', 'danger': '#e74c3c', 'warn': '#b9770e', 'btn_text': '#ffffff',
            'accent': 'transparent', 'accent_warn': '#b9770e',
            'font': '-apple-system,BlinkMacSystemFont,"Segoe UI",Roboto,Helvetica,Arial,sans-serif', 'font_css': '',
            'radius': '10px',
            'foot': escape(company.name or ''),
        }
