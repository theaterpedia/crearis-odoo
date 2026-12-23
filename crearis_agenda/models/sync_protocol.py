# -*- coding: utf-8 -*-
# Copyright 2026 theaterpedia.org
# License LGPL-3.0 or later (http://www.gnu.org/licenses/lgpl).
"""
System-event protocol: the frame a company's own module hooks into (HP 2026-12-23).

crearis_agenda prepares, the company's module (layer 2; for DAS Ei: agenda_dasei) executes.

Where rows go
    The company's ms_agenda_api JSON, key 'list_sysevents': a SharePoint list with the single-line text
    columns Title and Subject. Not set: the rows go to the Odoo log only.

A row
    Title    '<kind> <YYYY-MM-DD HH:MM:SS>'   (Berlin time)
    Subject  'k=v k=v | text · text'           (max 255; the k=v part is for machines, the text for people)

A sync run, in four steps
    1 prep    _protocol_prep(company, run)          before the import; read-only checks
    2 import  sync_all down the module chain        the existing sync
    3 post    _protocol_post(company, run, result)  after it; Odoo -> SharePoint writes, rows composed
    4 mark    _protocol_mark(company, run)          one 'odoo-sync' row after EVERY run, failed or skipped too
    Layer 2 wires it from its outermost sync_all:
        return self._protocol_run(company, lambda: super(<its class>, self).sync_all(company))
    run['scope'] says what the run brought over: 'all' (the full sync) or a part a layer-2 run names
    (DAS Ei: 'contacts'). The mark carries it right after ok=, so a reader never takes a partial run
    for a full one.

The weekly turnover
    cron_weekly_turnover() -> _protocol_weekly(company, run) -> one 'odoo-weekly' row per company with
    'list_sysevents' set.

`run` is a dict the hooks share: scope, ok (bool), mark_head [(k, v)], mark_text [str], text [str], rows [row].
The mark's Subject is: ok=<0|1> scope=<scope> <mark_head> | <mark_text> · <text>
Readers depend on it (dta's 'neuer Kontakt' reads Title and ok= by position): keep ok= first and the
Title's form, add new keys behind; tell the readers before a column or the list changes.
"""

import logging
from datetime import datetime

import pytz

from odoo import api, models

_logger = logging.getLogger(__name__)


class AgendaSyncProtocol(models.AbstractModel):
    _inherit = 'crearis.agenda.sync'

    # ---- hooks: layer 2 overrides them (call super first) -------------------------------------------

    def _protocol_prep(self, company, run):
        pass

    def _protocol_post(self, company, run, result):
        pass

    def _protocol_mark(self, company, run):
        """Runs with its own cursor (self.env), also after a failed run."""
        pass

    def _protocol_weekly(self, company, run):
        """Runs with its own cursor (self.env)."""
        pass

    # ---- the frame -----------------------------------------------------------------------------------

    @api.model
    def _protocol_new_run(self, scope='all'):
        return {
            'started': datetime.now(pytz.timezone('Europe/Berlin')).strftime('%Y-%m-%d %H:%M:%S'),
            'scope': scope, 'ok': True, 'mark_head': [], 'mark_text': [], 'text': [], 'rows': [],
        }

    @api.model
    def _protocol_sync_companies(self):
        """The companies the sync cron serves (the same selection as cron_sync_all_companies)."""
        return self.env['res.company'].sudo().search([
            ('ms_agenda_tenant_id', '!=', False),
            ('ms_agenda_client_id', '!=', False),
            ('ms_agenda_site_id', '!=', False),
            ('ms_agenda_sync_enabled', '=', True),
        ])

    @api.model
    def _protocol_row(self, kind, started, head, text):
        subject = ' '.join('%s=%s' % kv for kv in head)
        text = [t for t in text if t]
        if text:
            subject += ' | ' + ' · '.join(text)
        return {'Title': '%s %s' % (kind, started), 'Subject': subject[:255]}

    def _protocol_run(self, company, inner, scope='all'):
        run = self._protocol_new_run(scope)
        try:
            self._protocol_prep(company, run)
            result = inner()
            if result.get('skipped'):
                run['ok'] = False
                run['text'].append('skipped: %s' % result.get('reason'))
                return result
            self._protocol_post(company, run, result)
            return result
        except Exception as e:
            run['ok'] = False
            run['text'].append('failed: %s' % str(e)[:300])
            raise
        finally:
            self._protocol_close(company, run, 'odoo-sync', '_protocol_mark')

    def _protocol_close(self, company, run, kind, hook):
        """Let layer 2 add to the mark, then write the run's rows and the mark - with an own cursor,
        because the run's transaction may be broken when the run failed."""
        rows = list(run['rows'])
        try:
            with self.env.registry.cursor() as cr:
                env = api.Environment(cr, self.env.uid, {})
                me = env['crearis.agenda.sync']
                comp = env['res.company'].browse(company.id)
                try:
                    getattr(me, hook)(comp, run)
                except Exception as e:
                    _logger.exception('Protocol hook %s failed', hook)
                    run['ok'] = False
                    run['text'].append('%s failed: %s' % (hook, str(e)[:120]))
                head = [('ok', 1 if run['ok'] else 0)]
                if kind == 'odoo-sync':
                    head.append(('scope', run['scope']))
                rows.append(me._protocol_row(kind, run['started'], head + run['mark_head'],
                                             run['mark_text'] + run['text']))
                me._protocol_emit(comp, rows)
        except Exception:
            _logger.exception('Protocol rows could not be written: %s', rows)

    def _protocol_emit(self, company, rows):
        list_guid = (company.ms_agenda_api or {}).get('list_sysevents')
        for row in rows:
            _logger.info('Protocol %s: %s', row['Title'], row['Subject'])
            if list_guid:
                self._graph_request(company, 'POST', '/lists/%s/items' % list_guid, {'fields': row})

    @api.model
    def cron_weekly_turnover(self):
        for company in self.env['res.company'].sudo().search([]):
            if (company.ms_agenda_api or {}).get('list_sysevents'):
                run = self._protocol_new_run()
                self._protocol_close(company, run, 'odoo-weekly', '_protocol_weekly')
