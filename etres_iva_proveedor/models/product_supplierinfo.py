from odoo import fields, models


class ProductSupplierinfo(models.Model):
    _inherit = 'product.supplierinfo'

    etres_tax_ids = fields.Many2many(
        'account.tax', 'etres_supplierinfo_tax_rel', 'supplierinfo_id', 'tax_id',
        string="Impuestos", check_company=True,
        domain=[('type_tax_use', '=', 'purchase')],
        help="Impuestos de compra que aplica este proveedor a este producto. Vacío: se usan los impuestos "
             "de proveedor del producto.")
