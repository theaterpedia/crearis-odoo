# -*- coding: utf-8 -*-
# Copyright 2026 theaterpedia.org
# License LGPL-3.0 or later (http://www.gnu.org/licenses/lgpl).
"""
Contacts out: Odoo -> dta (SharePoint 'contacts'), and a mark after every sync run.

HP / CD 2026-12-22:
1. Everyone who came in through checkout, consultation or inquiry - a crearis.domainuser with
   role 'contact' on one of the company's websites - and has no ms_contact_id is brought into dta:
   - one dta contact with the same email: linked (opartner_id written if empty, ms_contact_id set);
     if its opartner_id points to another partner, or several contacts carry the email: reported,
     nothing written;
   - none: created with status 5 (LEAD:Interessent - HP: no new status), Notes 'odoo:website',
     automailing off, domain_code = the site the person came from, opartner_id filled.
   Addresses on our own domains are skipped. Running it twice is harmless: a contact created in a
   run that later rolled back is found by its email the next time and linked.
2. After every run - also a failed or skipped one - one mark: in the Odoo log and as a row in
   SYNC_LOG_LIST. No row at all means the run could not reach SharePoint.
3. Registration guard: a dta enrolment for someone who already has a registration on that event
   without a dta id takes that registration over (ms_id + current etag) instead of creating a
   second one; its state stays as it is until dta changes the enrolment.
"""

import logging
from datetime import datetime

import pytz

from odoo import api, models

_logger = logging.getLogger(__name__)

NEW_CONTACT_STATUS_ID = 5           # plan_contacts_status 'LEAD:Interessent'
NEW_CONTACT_TAG = 'odoo:website'    # contacts.Comments ('Notes')
# Run mark (HP 2026-12-22: start with the existing list 'test_errors', linked into dta; a list of its
# own once there is more to record). Both columns are single-line text, max 255:
#   Title    'odoo-sync YYYY-MM-DD HH:MM:SS'  (start of the run, Berlin time)
#   Subject  'ok=1 new=3 | <counts or the error>'
SYNC_LOG_LIST = 'cb6c7304-4185-45a4-91a1-8f37e9fe4de0'   # test_errors


def _own_address(email):
    domain = (email or '').rsplit('@', 1)[-1].lower()
    return (domain == 'dasei.eu' or domain.endswith('.dasei.eu')
            or 'crearis' in domain or 'theaterpedia' in domain)


class AgendaSyncContactsOut(models.AbstractModel):
    _inherit = 'crearis.agenda.sync'

    def sync_all(self, company):
        started = datetime.now(pytz.timezone('Europe/Berlin')).strftime('%Y-%m-%d %H:%M:%S')
        mark = {'ok': False, 'new': 0, 'note': ''}
        try:
            result = super().sync_all(company)
            if result.get('skipped'):
                mark['note'] = 'skipped: %s' % result.get('reason')
                return result
            out = self.sync_contacts_out(company)
            result['contacts_out'] = out
            failed = [k for k in ('contacts', 'registrations') if k not in result]
            mark['new'] = out['created']
            mark['ok'] = not failed and not out['errors']
            mark['note'] = 'events %s · contacts %s · registrations %s · out: created %s, linked %s, conflicts %s, errors %s%s' % (
                result.get('events'), result.get('contacts', '-'), result.get('registrations', '-'),
                out['created'], out['linked'], len(out['conflicts']), len(out['errors']),
                (' · failed: %s' % ', '.join(failed)) if failed else '')
            return result
        except Exception as e:
            mark['note'] = 'failed: %s' % str(e)[:400]
            raise
        finally:
            self._write_sync_mark(company, started, mark)

    def sync_contacts_out(self, company, partner_ids=None, dry_run=False):
        """Bring checkout / consultation / inquiry people without ms_contact_id into dta.

        partner_ids: limit to these partners (a test run); dry_run: plan only, write nothing.
        """
        stats = {'created': 0, 'linked': 0, 'skipped_own': 0, 'conflicts': [], 'errors': [], 'plan': []}
        list_guid = company.ms_list_contacts
        if not list_guid:
            return stats
        websites = self.env['website'].sudo().search([('company_id', '=', company.id)])
        domainusers = self.env['crearis.domainuser'].sudo().search([
            ('role', '=', 'contact'),
            ('domain_id', 'in', websites.ids),
            ('partner_id.ms_contact_id', '=', False),
            ('partner_id.active', '=', True),
        ])
        partners = domainusers.partner_id
        if partner_ids is not None:
            partners = partners.filtered(lambda p: p.id in partner_ids)
        if not partners:
            return stats

        by_email = {}
        for item in self._get_list_items(company, list_guid):
            email = (item.get('fields', {}).get('Email') or '').strip().lower()
            if email:
                by_email.setdefault(email, []).append(item)

        for partner in partners.sorted('id'):
            email = (partner.email or '').strip().lower()
            if not email:
                stats['errors'].append((partner.id, 'no email'))
                continue
            if _own_address(email):
                stats['skipped_own'] += 1
                continue
            hits = by_email.get(email, [])
            try:
                if len(hits) > 1:
                    stats['conflicts'].append((partner.id, 'several dta contacts', [h['id'] for h in hits]))
                elif hits:
                    self._contacts_out_link(company, list_guid, partner, hits[0], stats, dry_run)
                else:
                    self._contacts_out_create(company, list_guid, partner, domainusers, stats, dry_run)
            except Exception as e:
                _logger.exception('Contacts out failed for partner %s', partner.id)
                stats['errors'].append((partner.id, str(e)[:200]))
        _logger.info('Contacts out: created %s, linked %s, own skipped %s, conflicts %s, errors %s',
                     stats['created'], stats['linked'], stats['skipped_own'], stats['conflicts'], stats['errors'])
        return stats

    def _contacts_out_link(self, company, list_guid, partner, item, stats, dry_run):
        sp_id = str(item['id'])
        opartner = item.get('fields', {}).get('opartner_id')
        opartner = int(float(opartner)) if opartner not in (None, '') else None
        if opartner and opartner != partner.id:
            stats['conflicts'].append((partner.id, 'dta contact linked to another partner', sp_id, opartner))
            return
        stats['plan'].append((partner.id, 'link', sp_id))
        if dry_run:
            return
        if not opartner:
            self._patch_list_item(company, list_guid, sp_id, {'opartner_id': partner.id})
        partner.write({'ms_contact_id': sp_id})
        stats['linked'] += 1

    def _contacts_out_create(self, company, list_guid, partner, domainusers, stats, dry_run):
        site = partner.origin_domain_code or (
            domainusers.filtered(lambda d: d.partner_id == partner)[:1].domain_id.domain_code)
        values = {
            'Title': partner.lastname or partner.name,
            'FirstName': partner.firstname,
            'FullName': partner.name,
            'Email': partner.email.strip(),
            'WorkPhone': partner.phone,
            'CellPhone': partner.mobile,
            'WorkAddress': partner.street,
            'WorkZip': partner.zip,
            'WorkCity': partner.city,
            'StatusLookupId': NEW_CONTACT_STATUS_ID,
            'Comments': NEW_CONTACT_TAG,
            'automailing': False,
            'domain_code': site,
            'opartner_id': partner.id,
        }
        values = {k: v for k, v in values.items() if v not in (None, False, '') or k == 'automailing'}
        stats['plan'].append((partner.id, 'create', site))
        if dry_run:
            return
        created = self._graph_request(company, 'POST', '/lists/%s/items' % list_guid, {'fields': values})
        partner.write({
            'ms_contact_id': str(created['id']),
            'ms_version': created.get('@odata.etag', ''),
            'ms_contact_status': NEW_CONTACT_STATUS_ID,
        })
        stats['created'] += 1

    def _write_sync_mark(self, company, started, mark):
        _logger.info('Sync mark %s: ok=%s new_persons=%s %s', started, mark['ok'], mark['new'], mark['note'])
        if not SYNC_LOG_LIST:
            return
        row = {
            'Title': 'odoo-sync %s' % started,
            'Subject': ('ok=%d new=%d | %s' % (1 if mark['ok'] else 0, mark['new'], mark['note']))[:255],
        }
        try:
            # own cursor: the run's transaction may be broken when the run failed
            with self.env.registry.cursor() as cr:
                env = api.Environment(cr, self.env.uid, {})
                env['crearis.agenda.sync']._graph_request(
                    env['res.company'].browse(company.id), 'POST', '/lists/%s/items' % SYNC_LOG_LIST, {'fields': row})
        except Exception:
            _logger.exception('Sync mark could not be written to SharePoint')

    def _sync_registration(self, company, sp_item):
        sp_id = str(sp_item['id'])
        Registration = self.env['event.registration']
        if not Registration.search_count([('ms_id', '=', sp_id)]):
            sp_fields = sp_item.get('fields', {})
            event_sp_id = sp_fields.get('VeranstaltungLookupId')
            contact_sp_id = sp_fields.get('TeilnehmerLookupId')
            if event_sp_id and contact_sp_id:
                existing = Registration.search([
                    ('event_id.ms_id', '=', str(event_sp_id)),
                    ('partner_id.ms_contact_id', '=', str(contact_sp_id)),
                    ('ms_id', '=', False),
                    ('state', '!=', 'cancel'),
                ], limit=1)
                if existing:
                    existing.with_context(tracking_disable=True, mail_notrack=True).write({
                        'ms_id': sp_id,
                        'ms_version': sp_item.get('@odata.etag', ''),
                        'ms_synced': True,
                    })
                    _logger.info('Registration guard: dta enrolment %s takes over registration %s', sp_id, existing.id)
        return super()._sync_registration(company, sp_item)
