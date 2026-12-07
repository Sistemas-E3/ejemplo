from odoo import api, fields, models


class PurchaseOrderLine(models.Model):
    _inherit = 'purchase.order.line'

    @api.model
    def _etres_vendor_taxes(self, product, partner, company, date=None):
        """Purchase taxes set for ``product`` on the vendor price list of ``partner`` (empty when none).

        The vendor lines of the exact variant win over those of the product template; lines out of their
        validity dates or of another company are ignored. The vendor's parent company is used, as Odoo
        does for vendor prices. ``selected_seller_id`` is deliberately not read here: computing it while
        the taxes are computed leaves the product's vendor list stale (Odoo test
        test_supplier_list_in_product_with_multicompany).
        """
        if not product or not partner:
            return self.env['account.tax']
        vendor = partner.commercial_partner_id
        date = date or fields.Date.context_today(self)
        # A search (not product.seller_ids) so the multi-company record rules apply and the product's
        # cached vendor list is left untouched.
        sellers = self.env['product.supplierinfo'].with_company(company).search([
            ('partner_id', 'child_of', vendor.id),
            ('product_tmpl_id', '=', product.product_tmpl_id.id),
            ('product_id', 'in', [False, product.id]),
            ('company_id', 'in', [False, company.id]),
            ('etres_tax_ids', '!=', False),
            '|', ('date_start', '=', False), ('date_start', '<=', date),
            '|', ('date_end', '=', False), ('date_end', '>=', date),
        ])
        if not sellers:
            return self.env['account.tax']
        # Variant-specific lines first, then by the order of the vendor list.
        best = sellers.sorted(lambda s: (not s.product_id, s.sequence, s.id))[0]
        return best.etres_tax_ids._filter_taxes_by_company(company)

    def _compute_tax_id(self):
        super()._compute_tax_id()
        for line in self:
            line = line.with_company(line.company_id)
            order = line.order_id
            date = fields.Date.context_today(line, timestamp=order.date_order) if order.date_order else None
            taxes = self._etres_vendor_taxes(line.product_id, order.partner_id, line.company_id, date)
            if taxes:
                fpos = order.fiscal_position_id or order.fiscal_position_id._get_fiscal_position(order.partner_id)
                line.tax_ids = fpos.map_tax(taxes)

    @api.model
    def _prepare_purchase_order_line(self, product_id, product_qty, product_uom, company_id, partner_id, po):
        """Purchase orders made by replenishment rules also take the vendor's taxes."""
        values = super()._prepare_purchase_order_line(product_id, product_qty, product_uom, company_id, partner_id, po)
        taxes = self._etres_vendor_taxes(product_id, partner_id, company_id)
        if taxes:
            values['tax_ids'] = [(6, 0, po.fiscal_position_id.map_tax(taxes).ids)]
        return values
