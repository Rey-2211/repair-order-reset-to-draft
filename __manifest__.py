# -*- coding: utf-8 -*-
{
    'name': 'Repair Order Reset to Draft',
    'version': '16.0.1.0.0',
    'category': 'Repair',
    'summary': 'Enhanced Reset to Draft for Repair Orders with Invoice Cancellation',
    'description': """
Repair Order Reset to Draft
===========================
This module enhances the "Reset to Draft" functionality for Repair Orders (repair.order).

Features:
---------
* Cancel all related invoices (account.move)
* Unreconcile payments that have been paid
* Cancel related journal entries
* Reset repair order state to 'draft'
* Display success notification with count of cancelled invoices and journals

How it works:
-------------
1. Find invoices by:
   - Field invoice_origin = repair order name
   - Field ref = repair order name
   - Field invoice_id if exists on repair.order

2. For each invoice:
   - Unreconcile payment lines (account_type: asset_receivable, liability_payable)
   - Set to draft if state = posted
   - Cancel invoice

3. Reset repair order state to 'draft' using write()
4. Return notification with results

Error Handling:
---------------
* Try-catch for each invoice cancellation
* Logging for debugging
* User-friendly error messages
    """,
    'author': 'Custom Development',
    'website': '',
    'license': 'LGPL-3',
    'depends': [
        'repair',
        'account',
        'stock_account',
        'mtr_custom',  # For repair_id field on account.move
    ],
    'data': [
        'views/repair_order_views.xml',
    ],
    'installable': True,
    'application': False,
    'auto_install': False,
}
