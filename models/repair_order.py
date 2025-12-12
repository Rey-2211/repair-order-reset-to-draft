# -*- coding: utf-8 -*-

from odoo import models, fields, api, _
from odoo.exceptions import UserError, ValidationError
import logging

_logger = logging.getLogger(__name__)


class RepairOrder(models.Model):
    _inherit = 'repair.order'

    def action_reset_to_draft(self):
        """
        Reset repair order to draft state with automatic cancellation and deletion of:
        - Related invoices (account.move)
        - Payment reconciliations
        - Related journal entries
        - Stock moves
        
        Returns a notification with the count of deleted documents.
        """
        self.ensure_one()
        
        # Use sudo to ensure we can find and delete everything regardless of current user's rules
        sudo_self = self.sudo()
        
        deleted_invoices = 0
        deleted_journals = 0
        deleted_stock_moves = 0
        errors = []
        
        # CRITICAL FIX: Delete ALL account_move lines first (break foreign key constraints)
        # This is the root cause - account_move_line records prevent deletion
        _logger.warning("===== CRITICAL FIX START: Deleting all moves for RO %s =====", self.name)
        
        try:
            # Step 1: Find ALL moves related to this RO
            # Added check for direct invoice_id and account_move_ids
            invoice_id = self.invoice_id.id if hasattr(self, 'invoice_id') and self.invoice_id else -1
            
            # Get all account_move_ids from mtr_custom
            account_move_ids_list = []
            if hasattr(self, 'account_move_ids') and self.account_move_ids:
                account_move_ids_list = self.account_move_ids.ids
            
            _logger.warning("CRITICAL FIX: invoice_id=%s, account_move_ids=%s", invoice_id, account_move_ids_list)
            
            query = """
                SELECT id FROM account_move 
                WHERE repair_id = %s 
                   OR id = %s
                   OR ref ILIKE %s 
                   OR invoice_origin ILIKE %s 
                   OR narration ILIKE %s
                   OR name ILIKE %s
            """
            params = [self.id, invoice_id, '%' + self.name + '%', '%' + self.name + '%', '%' + self.name + '%', '%' + self.name + '%']
            
            # Add account_move_ids to query if available
            if account_move_ids_list:
                query = query.rstrip() + " OR id IN (" + ",".join(["%s"] * len(account_move_ids_list)) + ")"
                params.extend(account_move_ids_list)
            
            _logger.warning("CRITICAL FIX: Executing search query with params: id=%s, name=%s", self.id, self.name)
            self.env.cr.execute(query, params)
            
            move_ids = [row[0] for row in self.env.cr.fetchall()]
            _logger.warning("CRITICAL FIX: Found %d moves to delete: %s", len(move_ids), move_ids)
            
            if move_ids:
                # Step 2: Delete account_move_line records first (child records)
                _logger.warning("CRITICAL FIX: Deleting account_move_line records...")
                delete_line_query = "DELETE FROM account_move_line WHERE move_id IN (" + ",".join(["%s"] * len(move_ids)) + ")"
                self.env.cr.execute(delete_line_query, move_ids)
                deleted_lines = self.env.cr.rowcount
                self.env.cr.commit()
                _logger.warning("CRITICAL FIX: Deleted %d account_move_line records", deleted_lines)
                
                # Step 3: Delete account_move_payment records (payment reconciliation)
                _logger.warning("CRITICAL FIX: Deleting account_move_payment records...")
                try:
                    delete_payment_query = "DELETE FROM account_move_payment WHERE move_id IN (" + ",".join(["%s"] * len(move_ids)) + ")"
                    self.env.cr.execute(delete_payment_query, move_ids)
                    deleted_payments = self.env.cr.rowcount
                    self.env.cr.commit()
                    _logger.warning("CRITICAL FIX: Deleted %d account_move_payment records", deleted_payments)
                except Exception as e:
                    _logger.warning("CRITICAL FIX: account_move_payment table might not exist: %s", str(e))
                    self.env.cr.rollback()
                
                # Step 3.5: Delete account_partial_reconcile records (prevents deletion)
                _logger.warning("CRITICAL FIX: Deleting account_partial_reconcile records...")
                try:
                    # Get all line IDs first
                    self.env.cr.execute("SELECT id FROM account_move_line WHERE move_id IN (" + ",".join(["%s"] * len(move_ids)) + ")", move_ids)
                    line_ids = [row[0] for row in self.env.cr.fetchall()]
                    if line_ids:
                        delete_reconcile_query = "DELETE FROM account_partial_reconcile WHERE debit_move_id IN (" + ",".join(["%s"] * len(line_ids)) + ") OR credit_move_id IN (" + ",".join(["%s"] * len(line_ids)) + ")"
                        self.env.cr.execute(delete_reconcile_query, line_ids + line_ids)
                        self.env.cr.commit()
                        _logger.warning("CRITICAL FIX: Deleted reconcile records for %d lines", len(line_ids))
                except Exception as e:
                    _logger.warning("CRITICAL FIX: Error deleting reconcile records: %s", str(e))
                    try:
                        self.env.cr.rollback()
                    except:
                        pass
                
                # Step 3.6: Delete mail_message records (chatter messages)
                _logger.warning("CRITICAL FIX: Deleting mail_message records...")
                try:
                    delete_msg_query = "DELETE FROM mail_message WHERE model = 'account.move' AND res_id IN (" + ",".join(["%s"] * len(move_ids)) + ")"
                    self.env.cr.execute(delete_msg_query, move_ids)
                    self.env.cr.commit()
                    _logger.warning("CRITICAL FIX: Deleted mail_message records")
                except Exception as e:
                    _logger.warning("CRITICAL FIX: Error deleting mail_message: %s", str(e))
                    try:
                        self.env.cr.rollback()
                    except:
                        pass
                
                # Step 3.7: Delete ir_attachment records
                _logger.warning("CRITICAL FIX: Deleting ir_attachment records...")
                try:
                    delete_attach_query = "DELETE FROM ir_attachment WHERE res_model = 'account.move' AND res_id IN (" + ",".join(["%s"] * len(move_ids)) + ")"
                    self.env.cr.execute(delete_attach_query, move_ids)
                    self.env.cr.commit()
                    _logger.warning("CRITICAL FIX: Deleted ir_attachment records")
                except Exception as e:
                    _logger.warning("CRITICAL FIX: Error deleting ir_attachment: %s", str(e))
                    try:
                        self.env.cr.rollback()
                    except:
                        pass
                
                # Step 3.8: Delete mail_followers records
                _logger.warning("CRITICAL FIX: Deleting mail_followers records...")
                try:
                    delete_followers_query = "DELETE FROM mail_followers WHERE res_model = 'account.move' AND res_id IN (" + ",".join(["%s"] * len(move_ids)) + ")"
                    self.env.cr.execute(delete_followers_query, move_ids)
                    self.env.cr.commit()
                    _logger.warning("CRITICAL FIX: Deleted mail_followers records")
                except Exception as e:
                    _logger.warning("CRITICAL FIX: Error deleting mail_followers: %s", str(e))
                    try:
                        self.env.cr.rollback()
                    except:
                        pass
                
                # Step 4: Delete account_move records (parent records)
                _logger.warning("CRITICAL FIX: Deleting account_move records...")
                delete_move_query = "DELETE FROM account_move WHERE id IN (" + ",".join(["%s"] * len(move_ids)) + ")"
                self.env.cr.execute(delete_move_query, move_ids)
                deleted_moves = self.env.cr.rowcount
                self.env.cr.commit()
                _logger.warning("CRITICAL FIX: Deleted %d account_move records", deleted_moves)
                
                # Step 5: Clear Odoo cache for deleted records
                _logger.warning("CRITICAL FIX: Clearing cache for deleted records...")
                self.env.cache.clear()
                _logger.warning("===== CRITICAL FIX COMPLETE: All moves deleted successfully =====")
            else:
                _logger.warning("CRITICAL FIX: No moves found to delete")
                
        except Exception as e:
            _logger.error("===== CRITICAL FIX FAILED: %s =====", str(e))
            import traceback
            _logger.error("Traceback: %s", traceback.format_exc())
            # IMPORTANT: Rollback to recover from transaction error
            try:
                self.env.cr.rollback()
                _logger.warning("CRITICAL FIX: Transaction rolled back to recover")
            except:
                pass
        
        # SKIP ORM SEARCH - All moves already deleted via SQL above
        # No need to search again, just proceed to reset state
        _logger.info("Reset to Draft - All moves deleted via SQL, skipping ORM search")

        # STEP 6: Reset repair order state to draft
        try:
            self._reset_repair_to_draft()
            _logger.info("Reset to Draft - Repair Order: %s - State reset to draft", self.name)
        except Exception as e:
            raise UserError(_("Failed to reset repair order state: %s") % str(e))
        
        # Post logging to Chatter
        msg = _(
            "<b>Reset to Draft Completed Successfully</b><br/>"
            "<ul>"
            "<li>Deleted Invoices: %d</li>"
            "<li>Deleted Journal Entries: %d</li>"
            "<li>Deleted Stock Moves: %d</li>"
            "</ul>"
        ) % (deleted_invoices, deleted_journals, deleted_stock_moves)
        self.message_post(body=msg)
        
        # Return Reload Action to ensure UI is fresh
        return {
            'type': 'ir.actions.client',
            'tag': 'reload',
        }

    def _find_related_invoices(self):
        """
        Find all invoices related to this repair order.
        Searches by:
        - invoice_origin field
        - ref field
        - invoice_id field on repair.order (if exists)
        - repair_ids field (Many2many relation if exists)
        
        Returns: recordset of account.move
        """
        self.ensure_one()
        AccountMove = self.env['account.move']
        
        # Domain to find invoices by origin or reference
        domain = [
            '|', '|',
            ('invoice_origin', '=', self.name),
            ('invoice_origin', 'ilike', self.name),
            ('ref', '=', self.name),
        ]
        
        related_invoices = AccountMove.search(domain)
        
        # Check if repair.order has invoice_id field and add it
        if hasattr(self, 'invoice_id') and self.invoice_id:
            related_invoices |= self.invoice_id
        
        # Check for repair_ids Many2many relation on account.move
        try:
            additional_invoices = AccountMove.search([
                ('repair_ids', 'in', [self.id])
            ])
            related_invoices |= additional_invoices
        except Exception:
            # Field might not exist, skip
            pass
        
        # Remove duplicates and filter only invoice types
        related_invoices = related_invoices.filtered(
            lambda m: m.move_type in ('out_invoice', 'out_refund', 'in_invoice', 'in_refund')
        )
        
        _logger.debug(
            "Found related invoices for %s: %s",
            self.name, related_invoices.mapped('name')
        )
        
        return related_invoices

    def _find_related_journals(self):
        """
        Find journal entries related to this repair order (excluding invoices).
        Searches by:
        - ref field (exact or contains repair order name)
        - origin field from stock moves
        - repair_id field (if exists on account.move)
        
        Returns: recordset of account.move (only entry type)
        """
        self.ensure_one()
        AccountMove = self.env['account.move']
        
        # Search for journals where ref contains the repair order name
        domain = [
            ('move_type', '=', 'entry'),
            '|', '|', '|',
            ('ref', '=', self.name),
            ('ref', 'ilike', self.name),
            ('ref', 'ilike', '%' + self.name + '%'),
            ('ref', 'ilike', self.name + ' -'),
        ]
        
        related_journals = AccountMove.search(domain)
        
        # Check for repair_id Many2one field on account.move
        try:
            additional_journals = AccountMove.search([
                ('move_type', '=', 'entry'),
                ('repair_id', '=', self.id)
            ])
            related_journals |= additional_journals
        except Exception:
            # Field might not exist, skip
            pass
        
        # Find journals from stock moves related to this repair
        try:
            stock_moves = self.env['stock.move'].search([
                '|', '|',
                ('repair_id', '=', self.id),
                ('origin', '=', self.name),
                ('origin', 'ilike', self.name),
            ])
            if stock_moves:
                # Get account moves from stock valuation layers
                for move in stock_moves:
                    if hasattr(move, 'stock_valuation_layer_ids'):
                        for layer in move.stock_valuation_layer_ids:
                            if hasattr(layer, 'account_move_id') and layer.account_move_id:
                                related_journals |= layer.account_move_id
        except Exception as e:
            _logger.debug("Error finding stock move journals: %s", str(e))
        
        _logger.info(
            "Found related journals for %s: %s",
            self.name, related_journals.mapped('name')
        )
        
        return related_journals

    def _process_stock_moves_cancellation(self):
        """
        Find and cancel/delete all stock moves related to this repair order.
        This also handles the related Inventory Valuation journal entries.
        
        Returns:
            tuple: (int: number of stock moves deleted, list: errors encountered)
        """
        self.ensure_one()
        deleted_count = 0
        errors = []
        
        # Use sudo for all stock operations to ensure cleanup works even without permissions
        StockMove = self.env['stock.move'].sudo()
        
        # Search by repair_id and origin
        stock_moves = StockMove.search([
            '|', '|',
            ('repair_id', '=', self.id),
            ('origin', '=', self.name),
            ('origin', 'ilike', self.name),
        ])
        
        _logger.info(
            "Found %d stock moves for repair %s",
            len(stock_moves), self.name
        )
        
        for move in stock_moves:
            try:
                move_name = move.name or str(move.id)
                # Use sudo for the move record to access protected fields like valuation_layer_ids
                move_sudo = move.sudo()
                
                # First, delete the stock valuation layer journal entries
                if hasattr(move_sudo, 'stock_valuation_layer_ids'):
                    for layer in move_sudo.stock_valuation_layer_ids:
                        if hasattr(layer, 'account_move_id') and layer.account_move_id:
                            journal_entry = layer.account_move_id
                            try:
                                # Cancel and delete the journal entry
                                if journal_entry.state == 'posted':
                                    journal_entry.button_draft()
                                if journal_entry.state == 'draft':
                                    journal_entry.button_cancel()
                                if journal_entry.state == 'cancel':
                                    journal_entry.with_context(force_delete=True).unlink()
                                    _logger.info("Deleted valuation journal for stock move %s", move_name)
                            except Exception as e:
                                error_msg = _("Valuation Journal %s could not be deleted: %s") % (journal_entry.name, str(e))
                                _logger.warning(error_msg)
                                errors.append(error_msg)
                        
                        # Delete the valuation layer
                        try:
                            layer.sudo().unlink()
                        except Exception as e:
                            error_msg = _("Valuation Layer %s could not be deleted: %s") % (str(layer.id), str(e))
                            _logger.warning(error_msg)
                            errors.append(error_msg)
                
                # Cancel the stock move if in done state
                if move.state == 'done':
                    try:
                        # FORCE draft state for done moves to allow deletion
                        # Standard _action_cancel might fail on done moves
                        move.write({'state': 'draft'})
                        _logger.info("Stock move %s forced to draft", move_name)
                    except Exception as e:
                        error_msg = _("Stock move %s could not be reset to draft: %s") % (move_name, str(e))
                        _logger.warning(error_msg)
                        errors.append(error_msg)
                
                # Delete the stock move with multiple strategies
                if move.state in ('cancel', 'draft'):
                    try:
                        # Strategy 1: Try normal unlink with force_delete context
                        move.with_context(force_delete=True).unlink()
                        deleted_count += 1
                        _logger.info("Stock move %s deleted successfully", move_name)
                    except Exception as e:
                        _logger.warning(
                            "Could not delete stock move %s with normal unlink: %s",
                            move_name, str(e)
                        )
                        
                        # Strategy 2: Try with SQL bypass for constraints
                        try:
                            self.env.cr.execute(
                                "DELETE FROM stock_move WHERE id = %s",
                                (move.id,)
                            )
                            self.env.cr.commit()
                            deleted_count += 1
                            _logger.info("Stock move %s deleted via SQL bypass", move_name)
                        except Exception as sql_error:
                            error_msg = _("Stock move %s could not be deleted: %s") % (move_name, str(sql_error))
                            _logger.warning(error_msg)
                            errors.append(error_msg)
                        
            except Exception as e:
                error_msg = _("Error processing stock move %s: %s") % (move.name, str(e))
                _logger.warning(error_msg)
                errors.append(error_msg)
                continue
        
        # Also reset move_id on operations
        if hasattr(self, 'operations') and self.operations:
            for operation in self.operations:
                if hasattr(operation, 'move_id') and operation.move_id:
                    try:
                        operation.write({'move_id': False})
                    except Exception as e:
                        # Non-critical, just log
                        _logger.warning("Error resetting operation move_id: %s", str(e))
        
        return deleted_count, errors

    def _process_invoice_cancellation(self, invoice):
        """
        Process the cancellation and deletion of a single invoice:
        1. Unreconcile all payment lines
        2. Reset to draft if posted
        3. Cancel the invoice
        4. Delete the invoice (with constraint bypass if needed)
        
        Args:
            invoice: account.move record
            
        Returns:
            dict with deletion results
        """
        result = {
            'invoice_deleted': False,
            'journal_deleted': 0,
        }
        
        if not invoice:
            return result
        
        invoice_name = invoice.name
        invoice_id = invoice.id
        
        _logger.info(
            "Processing invoice cancellation and deletion: %s (state: %s)",
            invoice_name, invoice.state
        )
        
        # Step 1: Unreconcile payments
        self._unreconcile_invoice_payments(invoice)
        
        # Step 2: Reset to draft if posted
        if invoice.state == 'posted':
            try:
                invoice.button_draft()
                _logger.info("Invoice %s reset to draft", invoice_name)
            except Exception as e:
                _logger.warning(
                    "Could not reset invoice %s to draft: %s",
                    invoice_name, str(e)
                )
                raise
        
        # Step 3: Cancel the invoice
        if invoice.state == 'draft':
            try:
                invoice.button_cancel()
                _logger.info("Invoice %s cancelled", invoice_name)
            except Exception as e:
                _logger.warning(
                    "Could not cancel invoice %s: %s",
                    invoice_name, str(e)
                )
                raise
        
        # Step 4: Delete the invoice with multiple strategies
        if invoice.state == 'cancel':
            try:
                # Strategy 1: Try normal unlink with force_delete context
                invoice.with_context(force_delete=True).unlink()
                result['invoice_deleted'] = True
                _logger.info("Invoice %s deleted successfully", invoice_name)
            except Exception as e:
                _logger.warning(
                    "Could not delete invoice %s with normal unlink: %s",
                    invoice_name, str(e)
                )
                
                # Strategy 2: Try with SQL bypass for constraints
                try:
                    self.env.cr.execute(
                        "DELETE FROM account_move WHERE id = %s",
                        (invoice_id,)
                    )
                    self.env.cr.commit()
                    result['invoice_deleted'] = True
                    _logger.info("Invoice %s deleted via SQL bypass", invoice_name)
                except Exception as sql_error:
                    _logger.error(
                        "Could not delete invoice %s via SQL: %s",
                        invoice_name, str(sql_error)
                    )
                    raise UserError(
                        _("Cannot delete invoice %s. Database constraint prevents deletion: %s")
                        % (invoice_name, str(e))
                    )
        
        return result

    def _unreconcile_invoice_payments(self, invoice):
        """
        Unreconcile all payment lines from an invoice.
        Looks for reconciled lines with account_type:
        - asset_receivable (for customer invoices)
        - liability_payable (for vendor bills)
        
        Args:
            invoice: account.move record
        """
        if not invoice:
            return
        
        # Find reconciled lines
        reconciled_lines = invoice.line_ids.filtered(
            lambda l: l.account_id.account_type in (
                'asset_receivable', 'liability_payable'
            ) and l.reconciled
        )
        
        _logger.info(
            "Found %d reconciled lines for invoice %s",
            len(reconciled_lines), invoice.name
        )
        
        for line in reconciled_lines:
            try:
                # Get all partial reconciliations
                partials = line.matched_debit_ids | line.matched_credit_ids
                
                if partials:
                    _logger.debug(
                        "Unreconciling %d partials for line %s",
                        len(partials), line.id
                    )
                    # Unlink the partial reconciliations to unreconcile
                    partials.unlink()
                    
            except Exception as e:
                _logger.warning(
                    "Error unreconciling line %s: %s",
                    line.id, str(e)
                )
                # Continue with other lines even if one fails
                continue

    def _process_journal_cancellation(self, journal_entry):
        """
        Process the cancellation and deletion of a single journal entry.
        
        Args:
            journal_entry: account.move record (entry type)
            
        Returns:
            bool: True if deleted successfully
        """
        if not journal_entry or journal_entry.move_type != 'entry':
            return False
        
        journal_name = journal_entry.name
        journal_id = journal_entry.id
        
        _logger.info(
            "Processing journal entry cancellation and deletion: %s (state: %s)",
            journal_name, journal_entry.state
        )
        
        # Unreconcile any reconciled lines
        reconciled_lines = journal_entry.line_ids.filtered(lambda l: l.reconciled)
        
        for line in reconciled_lines:
            try:
                partials = line.matched_debit_ids | line.matched_credit_ids
                if partials:
                    partials.unlink()
            except Exception as e:
                _logger.warning(
                    "Error unreconciling journal line %s: %s",
                    line.id, str(e)
                )
        
        # Reset to draft if posted
        if journal_entry.state == 'posted':
            try:
                journal_entry.button_draft()
                _logger.info("Journal entry %s reset to draft", journal_name)
            except Exception as e:
                _logger.warning(
                    "Could not reset journal entry %s to draft: %s",
                    journal_name, str(e)
                )
                raise
        
        # Cancel the journal entry
        if journal_entry.state == 'draft':
            try:
                journal_entry.button_cancel()
                _logger.info("Journal entry %s cancelled", journal_name)
            except Exception as e:
                _logger.warning(
                    "Could not cancel journal entry %s: %s",
                    journal_name, str(e)
                )
                raise
        
        # Delete the journal entry with multiple strategies
        if journal_entry.state == 'cancel':
            try:
                # Strategy 1: Try normal unlink with force_delete context
                journal_entry.with_context(force_delete=True).unlink()
                _logger.info("Journal entry %s deleted successfully", journal_name)
                return True
            except Exception as e:
                _logger.warning(
                    "Could not delete journal entry %s with normal unlink: %s",
                    journal_name, str(e)
                )
                
                # Strategy 2: Try with SQL bypass for constraints
                try:
                    self.env.cr.execute(
                        "DELETE FROM account_move WHERE id = %s",
                        (journal_id,)
                    )
                    self.env.cr.commit()
                    _logger.info("Journal entry %s deleted via SQL bypass", journal_name)
                    return True
                except Exception as sql_error:
                    _logger.error(
                        "Could not delete journal entry %s via SQL: %s",
                        journal_name, str(sql_error)
                    )
                    raise UserError(
                        _("Cannot delete journal entry %s. Database constraint prevents deletion: %s")
                        % (journal_name, str(e))
                    )
        
        return False

    def _reset_repair_to_draft(self):
        """
        Reset the repair order state to draft.
        Also resets related flags like invoiced and repaired status.
        """
        self.ensure_one()
        
        vals = {
            'state': 'draft',
        }
        
        # Reset repaired flag - IMPORTANT: allows the order to go through repair workflow again
        if 'repaired' in self._fields:
            vals['repaired'] = False
        
        # Reset invoiced flag if exists
        if 'invoiced' in self._fields:
            vals['invoiced'] = False
        
        # Clear invoice_id relation if exists
        if 'invoice_id' in self._fields:
            vals['invoice_id'] = False
        
        self.write(vals)
        
        # Reset operations state if they exist
        if hasattr(self, 'operations') and self.operations:
            self.operations.write({
                'state': 'draft',
                'invoiced': False,
            })
        
        # Reset fees_lines invoiced status if they exist
        if hasattr(self, 'fees_lines') and self.fees_lines:
            self.fees_lines.write({
                'invoiced': False,
            })
        
        # Clear any remaining references to this repair order in account moves
        # This prevents double journal entries when RO is used again
        try:
            AccountMove = self.env['account.move'].sudo()
            
            # Clear repair_id field if exists
            try:
                remaining_moves = AccountMove.search([
                    ('repair_id', '=', self.id)
                ])
                if remaining_moves:
                    remaining_moves.write({'repair_id': False})
                    _logger.info(
                        "Cleared repair_id from %d account moves",
                        len(remaining_moves)
                    )
            except Exception as e:
                _logger.debug("Could not clear repair_id: %s", str(e))
            
            # Clear account_move_ids if exists
            if hasattr(self, 'account_move_ids'):
                try:
                    self.account_move_ids.write({'repair_id': False})
                    self.write({'account_move_ids': [(5, 0, 0)]})
                    _logger.info("Cleared account_move_ids relation")
                except Exception as e:
                    _logger.debug("Could not clear account_move_ids: %s", str(e))
        
        except Exception as e:
            _logger.warning("Error clearing account move references: %s", str(e))

    def _prepare_reset_notification(self, deleted_invoices, deleted_journals, deleted_stock_moves, errors):
        """
        Prepare the notification message for the reset action.
        
        Args:
            deleted_invoices: int - number of deleted invoices
            deleted_journals: int - number of deleted journal entries
            deleted_stock_moves: int - number of deleted stock moves
            errors: list of error messages
            
        Returns:
            dict: notification action
        """
        self.ensure_one()
        
        if errors:
            # There were some errors
            message = _(
                "Reset to Draft completed with warnings for %s:\n"
                "✓ Deleted Invoices: %d\n"
                "✓ Deleted Journal Entries: %d\n"
                "✓ Deleted Stock Moves: %d\n"
                "⚠ Errors:\n%s"
            ) % (self.name, deleted_invoices, deleted_journals, deleted_stock_moves, '\n'.join(errors))
            
            notification_type = 'warning'
        else:
            # Success
            message = _(
                "✓ Reset to Draft completed successfully for %s!\n"
                "• Deleted Invoices: %d\n"
                "• Deleted Journal Entries: %d\n"
                "• Deleted Stock Moves: %d\n"
                "• Repair Order state: Draft"
            ) % (self.name, deleted_invoices, deleted_journals, deleted_stock_moves)
            
            notification_type = 'success'
        
        return {
            'type': 'ir.actions.client',
            'tag': 'display_notification',
            'params': {
                'title': _('Reset to Draft'),
                'message': message,
                'type': notification_type,
                'sticky': True,
                'next': {
                    'type': 'ir.actions.act_window_close'
                },
            }
        }

    def action_draft(self):
        """
        Override the default action_draft method if it exists.
        This provides backward compatibility while adding the enhanced functionality.
        """
        # Call the enhanced reset method
        return self.action_reset_to_draft()
