# -*- coding: utf-8 -*-
# Copyright 2026 crearis.io
# License LGPL-3.0 or later (http://www.gnu.org/licenses/lgpl).
"""
Consultation links: a page with a button (HP 2026-12-23; Q-Q3 of 2026-11-30).

The links in the reconfirmation mail (44) used to act on a plain GET. Mail scanners such as Safe Links
open every link to inspect it, so a scanner could confirm or cancel a customer's consultation.

Now:
    GET  /consulting/confirm/<token>   shows the consultation and a button - changes nothing
    POST /consulting/confirm/<token>   confirms (the button)
    GET  /consulting/cancel/<token>    shows the consultation and a button - changes nothing
    POST /consulting/cancel/<token>    cancels (the button)
The rules are those of consulting.py (status, the 6-hour rule); times are shown in the host's time zone,
and 'contact us' names the address of the company the booking's website belongs to.
The POST needs no CSRF token: the secret token in the link is the authority, and a session check would
only break the button in browsers that block cookies (mail apps' in-app browsers).
The links are built on the booking's own website host: calendar_event_links.py.
"""

import logging

from markupsafe import Markup, escape

from odoo import fields, http
from odoo.http import request

from .consulting import ConsultingController

_logger = logging.getLogger(__name__)

WEEKDAYS = ['Montag', 'Dienstag', 'Mittwoch', 'Donnerstag', 'Freitag', 'Samstag', 'Sonntag']


class ConsultingPageController(ConsultingController):

    # ---- helpers -------------------------------------------------------------------------------------

    def _when(self, event):
        if not event.start:
            return event.name
        tz = event.user_id.tz or 'Europe/Berlin'
        local = fields.Datetime.context_timestamp(event.with_context(tz=tz), event.start)
        return '%s, %s um %s Uhr' % (WEEKDAYS[local.weekday()], local.strftime('%d.%m.%Y'), local.strftime('%H:%M'))

    def _contact(self, event):
        data = event.consulting_data if isinstance(event.consulting_data, dict) else {}
        website = request.env['website'].sudo().search([('domain_code', '=', data.get('domain_code') or '')], limit=1)
        company = website.company_id if website else (event.user_id.company_id or request.env.company)
        return company.sudo().email or ''

    def _contact_line(self, event):
        email = self._contact(event)
        return ' Bitte melde dich direkt bei uns: %s.' % email if email else ' Bitte melde dich direkt bei uns.'

    def _summary(self, event):
        host = event.user_id.name or ''
        return Markup('Deine Beratung am <strong>%s</strong>%s') % (
            self._when(event), Markup(' mit %s') % host if host else '')

    def _button_page(self, title, event, action, label, css, note=''):
        form = Markup(
            '<form method="post" action="/consulting/%s/%s" class="mt-4">'
            '<button type="submit" class="btn btn-%s btn-lg">%s</button>'
            '</form>') % (action, event.consulting_token, css, label)
        message = self._summary(event) + Markup('.') + (Markup('<br/>') + escape(note) if note else '') + form
        return self._render_result(title, message, success=True)

    def _cancel_refusal(self, event):
        """None if a cancel is allowed now, else the page that says why not."""
        if event.consulting_status not in ('pending_reconfirm', 'cancellable'):
            return self._render_result(
                'Absage nicht möglich',
                'Diese Beratung kann nicht mehr über diesen Link abgesagt werden.' + self._contact_line(event),
                success=False)
        if event.consulting_status == 'pending_reconfirm' and event.start:
            hours_until = (event.start - fields.Datetime.now()).total_seconds() / 3600
            if hours_until < 6:
                return self._render_result(
                    'Kurzfristige Absage',
                    'Die Beratung beginnt in weniger als 6 Stunden, deshalb ist eine Absage über diesen Link '
                    'nicht mehr möglich.' + self._contact_line(event),
                    success=False)
        return None

    def _invalid(self, kind):
        return self._render_result(
            'Link ungültig',
            'Dieser %s ist ungültig oder wurde bereits verwendet.' % kind,
            success=False)

    # ---- confirm ---------------------------------------------------------------------------------------

    @http.route('/consulting/confirm/<string:token>', type='http', auth='public', website=True, methods=['GET'])
    def confirm_consultation(self, token, **kwargs):
        event = self._get_event_by_token(token)
        if not event:
            return self._invalid('Bestätigungslink')
        if event.consulting_status != 'pending_reconfirm':
            return self._render_result('Bereits bestätigt', self._summary(event) + Markup(' ist bereits bestätigt.'))
        return self._button_page('Bist du dabei?', event, 'confirm', '✓ Ja, ich bin dabei', 'success')

    @http.route('/consulting/confirm/<string:token>', type='http', auth='public', website=True, methods=['POST'], csrf=False)
    def confirm_consultation_post(self, token, **kwargs):
        event = self._get_event_by_token(token)
        if not event:
            return self._invalid('Bestätigungslink')
        if event.consulting_status != 'pending_reconfirm':
            return self._render_result('Bereits bestätigt', self._summary(event) + Markup(' ist bereits bestätigt.'))
        event.action_reconfirm()
        event.message_post(body='✅ Beratung vom Kunden bestätigt (Seite mit Button)', message_type='notification')
        _logger.info('Consultation reconfirmed via page: event %s', event.id)
        return self._render_result(
            'Bestätigt!', self._summary(event) + Markup(' ist jetzt verbindlich bestätigt. Wir freuen uns auf dich!'))

    # ---- cancel ----------------------------------------------------------------------------------------

    @http.route('/consulting/cancel/<string:token>', type='http', auth='public', website=True, methods=['GET'])
    def cancel_consultation(self, token, **kwargs):
        event = self._get_event_by_token(token)
        if not event:
            return self._invalid('Absagelink')
        refusal = self._cancel_refusal(event)
        if refusal:
            return refusal
        return self._button_page('Termin absagen?', event, 'cancel', '✗ Termin absagen', 'danger',
                                 note='Du kannst danach jederzeit einen neuen Termin buchen.')

    @http.route('/consulting/cancel/<string:token>', type='http', auth='public', website=True, methods=['POST'], csrf=False)
    def cancel_consultation_post(self, token, **kwargs):
        event = self._get_event_by_token(token)
        if not event:
            return self._invalid('Absagelink')
        refusal = self._cancel_refusal(event)
        if refusal:
            return refusal
        summary = self._summary(event)
        event.action_cancel_consultation()
        _logger.info('Consultation cancelled via page: event %s', event.id)
        return self._render_result(
            'Abgesagt', summary + Markup(' wurde abgesagt. Du kannst jederzeit einen neuen Termin buchen.'))
