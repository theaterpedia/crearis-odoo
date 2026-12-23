# -*- coding: utf-8 -*-
# Copyright 2026 theaterpedia.org
# License LGPL-3.0 or later (http://www.gnu.org/licenses/lgpl).
"""
DAS Ei's layer of the system-event protocol - the frame is crearis_agenda/sync_protocol.py.
Convention: _meta hei/conventions/fortnight-turnover.md (HP, CD, CP dasei, 2026-12-23).

This file must stay the LAST import of agenda_dasei/models: its sync_all is then the outermost one,
so the mark is written after every step of agenda_dasei's sync (contacts, registrations).

The 'odoo-sync' row (after every run):
    ok=1 scope=all new=0 bmax=1 ev=53 | bookings/day 17.12:0 ... 23.12:0 · events .. · contacts .. · out: ..
    scope  all = the full sync (cron 25, Sync Now) · contacts = the daily contacts-only run (cron_contacts_run)
    new    contacts created in dta by this run (sync_contacts_out.py)
    bmax   the busiest of the last BOOKING_DAYS days (website bookings; CD's alert: more than 10 a day)
    ev     events created + updated by the import (scope all only): the website's event data is stale
           until the next export -> import -> build

The 'odoo-weekly' row (cron_weekly_turnover, FRI 24:00):
    ok=1 windows14=0 booked14=0 next_slot=- bookings=0 consultations=0 inquiries=0 persons=0 | ...
    windows14 / booked14  consulting windows / booked consultations of the next 14 days
    next_slot             the day of the first window within NEXT_SLOT_DAYS that a booking or block does
                          not fully cover; '-' if none
    bookings .. persons   levels of the past 7 days, of what came in through the company's websites
                          (records the websites' public user created): checkout registrations,
                          consultations booked, email inquiries, new persons. Levels, ours, measured.

HP 2026-12-23: no automatic mail from Odoo when an enrolment is confirmed in dta - the import runs
registrations with install_mode, so Odoo's mail schedulers do not fire on a state change from dta.
"""

import logging
from datetime import datetime, time, timedelta

import pytz

from odoo import api, fields, models

_logger = logging.getLogger(__name__)

BOOKING_DAYS = 7
SLOT_DAYS = 14
NEXT_SLOT_DAYS = 56
WINDOW_CATEGORY = 'Consulting Window'       # = graphql_theaterpedia/schemas/consulting.py
MEETING_CATEGORY = 'Consulting Meeting'
BLOCKED_CATEGORY = 'Consulting Blocked'

_EVENT_STATS = {}                           # company id -> sync_events() stats of the run in progress


def _since_berlin_days(days):
    """(first Berlin date, its 00:00 in naive UTC) for a window of `days` days ending today."""
    tz = pytz.timezone('Europe/Berlin')
    first = datetime.now(tz).date() - timedelta(days=days - 1)
    return first, tz.localize(datetime.combine(first, time.min)).astimezone(pytz.utc).replace(tzinfo=None)


def _bookings_per_day(env, company, days=BOOKING_DAYS):
    """Website bookings (registrations the checkout made as the website's public user) per Berlin day."""
    first, since = _since_berlin_days(days)
    users = env['website'].sudo().search([('company_id', '=', company.id)]).user_id
    env.cr.execute("""
        SELECT (r.create_date AT TIME ZONE 'UTC' AT TIME ZONE 'Europe/Berlin')::date, count(*)
          FROM event_registration r
         WHERE r.ms_id IS NULL AND r.create_uid IN %s AND r.create_date >= %s
         GROUP BY 1""", [tuple(users.ids) or (0,), since])
    counts = dict(env.cr.fetchall())
    return [(first + timedelta(days=i), counts.get(first + timedelta(days=i), 0)) for i in range(days)]


class AgendaSyncProtocolDasei(models.AbstractModel):
    _inherit = 'crearis.agenda.sync'

    # ---- wiring ------------------------------------------------------------------------------------

    def sync_all(self, company):
        return self._protocol_run(company, lambda: super(AgendaSyncProtocolDasei, self).sync_all(company))

    def sync_events(self, company):
        stats = super().sync_events(company)
        _EVENT_STATS[company.id] = stats
        return stats

    def _sync_registration(self, company, sp_item):
        # HP 2026-12-23: a state change from dta never mails from Odoo (create already ran this way)
        return super(AgendaSyncProtocolDasei, self.with_context(install_mode=True))._sync_registration(company, sp_item)

    @api.model
    def cron_contacts_run(self):
        """The daily contacts-only run (fortnight-turnover §5.3 a): new persons into dta + the mark."""
        for company in self._protocol_sync_companies():
            try:
                self._protocol_run(company, lambda c=company: self._contacts_only(c), scope='contacts')
            except Exception:
                _logger.exception('Contacts-only run failed for %s', company.name)

    def _contacts_only(self, company):
        started = company.ms_agenda_sync_started
        if started and (fields.Datetime.now() - started).total_seconds() < self.SYNC_LOCK_TIMEOUT:
            return {'skipped': True, 'reason': 'already_running'}
        company.sudo().write({'ms_agenda_sync_started': fields.Datetime.now()})
        try:
            return {'contacts_out': self.sync_contacts_out(company)}
        finally:
            company.sudo().write({'ms_agenda_sync_started': False})

    # ---- hooks ---------------------------------------------------------------------------------------

    def _protocol_post(self, company, run, result):
        super()._protocol_post(company, run, result)
        if run['scope'] == 'contacts':
            out = result.get('contacts_out') or {'created': 0, 'linked': 0, 'conflicts': [], 'errors': []}
            prefix, failed = '', []
        else:
            out = self.sync_contacts_out(company)
            ev = _EVENT_STATS.pop(company.id, {})
            run['ev'] = (ev.get('created') or 0) + (ev.get('updated') or 0)
            failed = [k for k in ('contacts', 'registrations') if k not in result]
            prefix = 'events %s · contacts %s · registrations %s · ' % (
                result.get('events'), result.get('contacts', '-'), result.get('registrations', '-'))
        run['out'] = out
        if failed or out['errors']:
            run['ok'] = False
        run['text'].append('%sout: created %s, linked %s, conflicts %s, errors %s%s' % (
            prefix, out['created'], out['linked'], len(out['conflicts']), len(out['errors']),
            (' · failed: %s' % ', '.join(failed)) if failed else ''))

    def _protocol_mark(self, company, run):
        super()._protocol_mark(company, run)
        per_day = _bookings_per_day(self.env, company)
        run['mark_head'] += [('new', run.get('out', {}).get('created', 0)), ('bmax', max(n for _d, n in per_day))]
        if run['scope'] == 'all' and 'ev' in run:
            run['mark_head'].append(('ev', run['ev']))
        run['mark_text'].append('bookings/day ' + ' '.join('%s:%d' % (d.strftime('%d.%m'), n) for d, n in per_day))

    def _protocol_weekly(self, company, run):
        super()._protocol_weekly(company, run)
        Event = self.env['calendar.event'].sudo()
        Type = self.env['calendar.event.type'].sudo()
        window = Type.search([('name', '=ilike', WINDOW_CATEGORY)], limit=1)
        meeting = Type.search([('name', '=ilike', MEETING_CATEGORY)], limit=1)
        blocked = Type.search([('name', '=ilike', BLOCKED_CATEGORY)], limit=1)
        websites = self.env['website'].sudo().search([('company_id', '=', company.id)])
        execs = self.env['crearis.domainuser'].sudo().search([
            ('role', '=', 'exec'), ('domain_id', 'in', websites.ids), ('user_id', '!=', False)]).user_id
        now = datetime.now()
        span = [('user_id', 'in', execs.ids), ('stop', '>=', now), ('start', '<=', now + timedelta(days=SLOT_DAYS))]
        windows = Event.search_count(span + [('categ_ids', 'in', window.ids)]) if window else 0
        booked = Event.search_count(span + [('categ_ids', 'in', meeting.ids)]) if meeting else 0

        next_slot = '-'
        if window:
            ahead = [('user_id', 'in', execs.ids), ('stop', '>=', now), ('start', '<=', now + timedelta(days=NEXT_SLOT_DAYS))]
            taken = Event.search(ahead + [('categ_ids', 'in', (meeting | blocked).ids)]) if (meeting or blocked) else Event
            for w in Event.search(ahead + [('categ_ids', 'in', window.ids)], order='start asc'):
                start = max(w.start, now)
                covered = taken.filtered(lambda e: e.user_id == w.user_id and e.start <= start and e.stop >= w.stop)
                if not covered:
                    next_slot = fields.Datetime.context_timestamp(self.with_context(tz='Europe/Berlin'), start).strftime('%Y-%m-%d')
                    break

        first, since = _since_berlin_days(7)
        public = websites.user_id.ids or [0]
        bookings = self.env['event.registration'].sudo().search_count([
            ('ms_id', '=', False), ('create_uid', 'in', public), ('create_date', '>=', since)])
        consultations = Event.search_count([
            ('categ_ids', 'in', meeting.ids), ('create_uid', 'in', public), ('create_date', '>=', since)]) if meeting else 0
        inquiries = self.env['crm.lead'].sudo().with_context(active_test=False).search_count([
            ('create_uid', 'in', public), ('create_date', '>=', since)])
        persons = len(self.env['crearis.domainuser'].sudo().search([
            ('role', '=', 'contact'), ('domain_id', 'in', websites.ids),
            ('partner_id.create_uid', 'in', public), ('partner_id.create_date', '>=', since)]).partner_id)

        run['mark_head'] += [('windows%d' % SLOT_DAYS, windows), ('booked%d' % SLOT_DAYS, booked), ('next_slot', next_slot),
                             ('bookings', bookings), ('consultations', consultations),
                             ('inquiries', inquiries), ('persons', persons)]
        if not windows and next_slot == '-':
            last = Event.search([('user_id', 'in', execs.ids), ('categ_ids', 'in', window.ids)],
                                order='stop desc', limit=1) if window else Event
            run['mark_text'].append('consulting: no window in the next %d days%s' % (
                SLOT_DAYS, ' (last one ended %s)' % last.stop.strftime('%d.%m.%Y') if last else ''))
        run['mark_text'].append('week %s–%s: levels, ours, measured' % (
            first.strftime('%d.%m.'), (first + timedelta(days=6)).strftime('%d.%m.')))
