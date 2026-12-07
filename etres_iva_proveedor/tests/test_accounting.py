from unittest import SkipTest

from odoo import Command
from odoo.addons.account.tests.common import AccountTestInvoicingCommon
from odoo.modules.registry import Registry
from odoo.tests import Form, tagged
from odoo.tests.common import get_db_name


@tagged('post_install', '-at_install', 'post_install_l10n')
class TestVendorTaxesAccounting(AccountTestInvoicingCommon):
    """With the Mexican chart: any purchase tax (VAT, withholdings, IEPS) set per vendor reaches the
    vendor bill and its journal entry exactly as if it had been chosen by hand."""

    @classmethod
    @AccountTestInvoicingCommon.setup_country('mx')
    def setUpClass(cls):
        if 'l10n_mx' not in Registry(get_db_name())._init_modules:
            raise SkipTest("Needs the Mexican localization (l10n_mx)")
        super().setUpClass()
        cls.tax = lambda xmlid: cls.env['account.chart.template'].ref(xmlid)
        cls.vat8 = cls.tax('tax16')        # 8% (franja fronteriza)
        cls.vat16 = cls.tax('tax14')       # 16%
        cls.wh_vat = cls.tax('tax7')       # retención IVA 10.67%
        cls.wh_isr = cls.tax('tax2')       # retención ISR 10%
        cls.ieps = cls.tax('ieps_8_purchase')
        cls.exempt = cls.tax('tax20')
        cls.vendor = cls.env['res.partner'].create({'name': 'Proveedor persona física', 'country_id': cls.env.ref('base.mx').id})
        cls.other = cls.env['res.partner'].create({'name': 'Proveedor nacional', 'country_id': cls.env.ref('base.mx').id})
        cls.item = cls.env['product.product'].create({
            'name': 'Servicio de instalación', 'type': 'service', 'purchase_ok': True,
            'purchase_method': 'purchase', 'supplier_taxes_id': [Command.set(cls.vat16.ids)],
        })
        cls.env['product.supplierinfo'].create({
            'partner_id': cls.vendor.id, 'product_tmpl_id': cls.item.product_tmpl_id.id, 'price': 1000,
            'etres_tax_ids': [Command.set((cls.vat8 | cls.wh_vat | cls.wh_isr).ids)],
        })

    def _bill_from_order(self, partner, qty=1):
        form = Form(self.env['purchase.order'])
        form.partner_id = partner
        with form.order_line.new() as line:
            line.product_id = self.item
            line.product_qty = qty
            line.price_unit = 1000
        order = form.save()
        order.button_confirm()
        order.action_create_invoice()
        bill = order.invoice_ids
        bill.invoice_date = bill.date = '2026-12-01'
        bill.action_post()
        return order, bill

    def _manual_bill(self, partner, taxes):
        bill = self.env['account.move'].create({
            'move_type': 'in_invoice', 'partner_id': partner.id, 'invoice_date': '2026-12-01', 'date': '2026-12-01',
            'invoice_line_ids': [Command.create({'product_id': self.item.id, 'quantity': 1, 'price_unit': 1000,
                                                 'tax_ids': [Command.set(taxes.ids)]})],
        })
        bill.action_post()
        return bill

    @staticmethod
    def _entry(bill):
        return sorted((line.account_id.id, line.tax_line_id.id, round(line.balance, 2))
                      for line in bill.line_ids)

    def test_vat_and_withholdings_reach_the_books(self):
        order, bill = self._bill_from_order(self.vendor)
        taxes = self.vat8 | self.wh_vat | self.wh_isr
        self.assertEqual(order.order_line.tax_ids, taxes)
        self.assertEqual(bill.invoice_line_ids.tax_ids, taxes)
        self.assertEqual(bill.state, 'posted')
        # 1000 + 8% VAT - 10.67% VAT withheld - 10% ISR withheld
        self.assertAlmostEqual(bill.amount_untaxed, 1000.0)
        self.assertAlmostEqual(bill.amount_tax, 80.0 - 106.67 - 100.0, places=2)
        # Same journal entry (accounts, tax lines, amounts) as a bill with the same taxes chosen by hand.
        self.assertEqual(self._entry(bill), self._entry(self._manual_bill(self.vendor, taxes)))

    def test_other_vendor_keeps_product_tax(self):
        order, bill = self._bill_from_order(self.other)
        self.assertEqual(bill.invoice_line_ids.tax_ids, self.vat16)
        self.assertAlmostEqual(bill.amount_tax, 160.0)
        self.assertEqual(self._entry(bill), self._entry(self._manual_bill(self.other, self.vat16)))

    def test_any_purchase_tax_can_be_chosen(self):
        info = self.item.seller_ids.filtered(lambda s: s.partner_id == self.vendor)
        for taxes in (self.ieps | self.vat16, self.exempt):
            info.etres_tax_ids = taxes
            order, bill = self._bill_from_order(self.vendor)
            self.assertEqual(bill.invoice_line_ids.tax_ids, taxes)
            self.assertEqual(self._entry(bill), self._entry(self._manual_bill(self.vendor, taxes)))
