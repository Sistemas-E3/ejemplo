from datetime import timedelta

from odoo import fields
from odoo.tests import Form, TransactionCase, tagged


@tagged('post_install', '-at_install')
class TestVendorTaxes(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.company = cls.env.company
        Tax = cls.env['account.tax']
        cls.iva16 = Tax.create({'name': 'IVA 16% compras', 'amount': 16, 'type_tax_use': 'purchase'})
        cls.iva8 = Tax.create({'name': 'IVA 8% frontera compras', 'amount': 8, 'type_tax_use': 'purchase'})
        cls.iva0 = Tax.create({'name': 'IVA 0% compras', 'amount': 0, 'type_tax_use': 'purchase'})
        cls.border = cls.env['res.partner'].create({'name': 'Proveedor Frontera', 'is_company': True})
        cls.national = cls.env['res.partner'].create({'name': 'Proveedor Nacional', 'is_company': True})
        cls.product = cls.env['product.product'].create({
            'name': 'Cemento', 'purchase_ok': True, 'standard_price': 100,
            'supplier_taxes_id': [(6, 0, cls.iva16.ids)],
        })
        cls.env['product.supplierinfo'].create([
            {'partner_id': cls.border.id, 'product_tmpl_id': cls.product.product_tmpl_id.id, 'price': 90,
             'etres_tax_ids': [(6, 0, cls.iva8.ids)]},
            {'partner_id': cls.national.id, 'product_tmpl_id': cls.product.product_tmpl_id.id, 'price': 95},
        ])

    def _order(self, partner, qty=10):
        form = Form(self.env['purchase.order'])
        form.partner_id = partner
        with form.order_line.new() as line:
            line.product_id = self.product
            line.product_qty = qty
        return form

    def test_vendor_tax_is_used(self):
        order = self._order(self.border).save()
        self.assertEqual(order.order_line.tax_ids, self.iva8)
        self.assertEqual(order.order_line.price_unit, 90)

    def test_product_tax_when_vendor_has_none(self):
        order = self._order(self.national).save()
        self.assertEqual(order.order_line.tax_ids, self.iva16)

    def test_vendor_without_price_list_line(self):
        other = self.env['res.partner'].create({'name': 'Otro'})
        order = self._order(other).save()
        self.assertEqual(order.order_line.tax_ids, self.iva16)

    def test_manual_change_is_kept(self):
        form = self._order(self.border)
        with form.order_line.edit(0) as line:
            line.tax_ids.clear()
            line.tax_ids.add(self.iva0)
            line.product_qty = 25
        order = form.save()
        self.assertEqual(order.order_line.tax_ids, self.iva0, "Changing the quantity keeps the tax set by hand")
        order.order_line.product_qty = 30
        self.assertEqual(order.order_line.tax_ids, self.iva0)

    def test_changing_vendor_updates_tax(self):
        form = self._order(self.border)
        form.partner_id = self.national
        order = form.save()
        self.assertEqual(order.order_line.tax_ids, self.iva16)

    def test_fiscal_position_still_applies(self):
        fpos = self.env['account.fiscal.position'].create({'name': 'Exento'})
        self.iva0.fiscal_position_ids = fpos
        self.iva0.original_tax_ids = self.iva8
        self.border.property_account_position_id = fpos
        order = self._order(self.border).save()
        self.assertEqual(order.order_line.tax_ids, self.iva0, "Vendor tax 8% mapped by the vendor's fiscal position")

    def test_variant_line_wins_and_dates(self):
        info = self.env['product.supplierinfo'].create({
            'partner_id': self.border.id, 'product_id': self.product.id, 'product_tmpl_id': self.product.product_tmpl_id.id,
            'price': 90, 'etres_tax_ids': [(6, 0, self.iva0.ids)], 'sequence': 99,
        })
        Line = self.env['purchase.order.line']
        self.assertEqual(Line._etres_vendor_taxes(self.product, self.border, self.company), self.iva0)
        info.date_end = fields.Date.today() - timedelta(days=1)
        self.assertEqual(Line._etres_vendor_taxes(self.product, self.border, self.company), self.iva8,
                         "An expired vendor line is ignored")

    def test_contact_of_the_vendor(self):
        contact = self.env['res.partner'].create({'name': 'Compras Frontera', 'parent_id': self.border.id})
        order = self._order(contact).save()
        self.assertEqual(order.order_line.tax_ids, self.iva8, "A contact of the vendor company uses its taxes")

    def test_replenishment_order_line(self):
        po = self.env['purchase.order'].create({'partner_id': self.border.id})
        values = self.env['purchase.order.line']._prepare_purchase_order_line(
            self.product, 5, self.product.uom_id, self.company, self.border, po)
        self.assertEqual(values['tax_ids'], [(6, 0, self.iva8.ids)])

    def test_bill_from_order_keeps_tax(self):
        order = self._order(self.border).save()
        order.button_confirm()
        order.order_line.qty_received = 10
        order.action_create_invoice()
        self.assertEqual(order.invoice_ids.invoice_line_ids.filtered('product_id').tax_ids, self.iva8)

    # Other modules (e.g. a purchase request module) that create purchase orders by code.

    def test_order_created_by_code_with_lines(self):
        order = self.env['purchase.order'].create({
            'partner_id': self.border.id,
            'order_line': [(0, 0, {'product_id': self.product.id, 'product_qty': 3})],
        })
        self.assertEqual(order.order_line.tax_ids, self.iva8)

    def test_line_added_by_code(self):
        order = self.env['purchase.order'].create({'partner_id': self.border.id})
        line = self.env['purchase.order.line'].create({'order_id': order.id, 'product_id': self.product.id, 'product_qty': 2})
        self.assertEqual(line.tax_ids, self.iva8)

    def test_taxes_given_by_code_are_respected(self):
        order = self.env['purchase.order'].create({
            'partner_id': self.border.id,
            'order_line': [(0, 0, {'product_id': self.product.id, 'product_qty': 3,
                                   'tax_ids': [(6, 0, self.iva16.ids)]})],
        })
        self.assertEqual(order.order_line.tax_ids, self.iva16, "Taxes passed explicitly are not replaced")

    def test_taxes_of_another_company_are_ignored(self):
        other_company = self.env['res.company'].create({'name': 'Otra empresa', 'country_id': self.env.ref('base.mx').id})
        group = self.env['account.tax.group'].create({'name': 'IVA', 'company_id': other_company.id})
        foreign_tax = self.env['account.tax'].with_company(other_company).create(
            {'name': 'IVA otra empresa', 'amount': 5, 'type_tax_use': 'purchase', 'company_id': other_company.id,
             'tax_group_id': group.id, 'country_id': other_company.country_id.id})
        info = self.product.seller_ids.filtered(lambda s: s.partner_id == self.border)
        info.etres_tax_ids = foreign_tax
        order = self._order(self.border).save()
        self.assertEqual(order.order_line.tax_ids, self.iva16, "Taxes of another company fall back to the product's")
