from odoo import api, models


class PurchaseOrder(models.Model):
    _inherit = 'purchase.order'

    @api.onchange('partner_id')
    def _onchange_partner_id_etres_vendor_taxes(self):
        """The taxes of the lines depend on the vendor: take the new vendor's when it changes."""
        self.order_line.filtered('product_id')._compute_tax_id()
