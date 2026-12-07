{
    'name': 'Impuestos por proveedor',
    'version': '19.0.1.0.0',
    'category': 'Inventory/Purchase',
    'summary': 'Impuestos de compra (IVA) distintos para un mismo producto según el proveedor',
    'description': """
Impuestos por proveedor
=======================

* En la lista de proveedores de cada producto (pestaña Compra) se indican los impuestos de compra
  que aplica ese proveedor a ese producto (por ejemplo IVA 8% frontera en uno y 16% en otro).
* En la orden de compra el impuesto de la línea se llena solo con el del proveedor de la orden;
  si no tiene uno propio se usa el impuesto de proveedor del producto, como siempre.
* El impuesto de la línea se puede cambiar a mano; cambiar la cantidad no lo reinicia.
* También aplica a las órdenes que crean las reglas de reabastecimiento.
* La posición fiscal del proveedor se sigue aplicando sobre el impuesto resultante.
""",
    'author': 'Constructora Etres',
    'license': 'LGPL-3',
    'depends': ['purchase'],
    'data': [
        'views/product_supplierinfo_views.xml',
    ],
    'installable': True,
}
