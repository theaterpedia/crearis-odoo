# -*- coding: utf-8 -*-
# Copyright 2024 theaterpedia.org
# License LGPL-3.0 or later (http://www.gnu.org/licenses/lgpl).

from . import event
from . import res_partner
from . import sync_partner
from . import sync_referenten
from . import course
from . import course_participation
from . import sync_kurse
from . import sync_registrations
# TODO: Refactor product_template to crearis_event_package module
# from . import product_template
# TODO: Refactor sync_product to crearis_event_package module
# from . import sync_product
from . import sync_contacts_out
from . import sync_protocol_dasei
from . import website_dasei_look  # a website model; sync_protocol_dasei stays the last crearis.agenda.sync class
