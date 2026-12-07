# Impuestos por proveedor (`etres_iva_proveedor`)

Permite que un mismo producto lleve un impuesto de compra (IVA) distinto según el proveedor.

## Configuración

1. *Inventario* (o *Compras*) › *Productos* › el producto › pestaña **Compra**.
2. En la lista de proveedores, columna **Impuestos**: el IVA que aplica ese proveedor a ese producto
   (por ejemplo *IVA 8%* para el proveedor de la franja fronteriza).
3. Si se deja vacío, ese proveedor usa los **Impuestos de proveedor** del producto, como siempre.

Se puede elegir **cualquier impuesto de compra** registrado en Odoo, y varios a la vez: IVA 16%, 8% o exento,
retenciones de IVA e ISR, IEPS, etc.

## Contabilidad

El módulo solo decide qué impuestos lleva la línea de la orden de compra. La factura y su asiento contable los
genera Odoo con sus impuestos estándar (cuentas, cuadrícula de impuestos, IVA en base a flujo de efectivo, DIOT),
igual que si se hubieran elegido a mano. Las pruebas `tests/test_accounting.py` lo comprueban con la
localización mexicana: el asiento de una factura creada desde la orden es idéntico al de una factura capturada a
mano con los mismos impuestos.

La columna también está en *Compras › Configuración › Listas de precios de proveedores*.

## En la orden de compra

- Al elegir el producto, el impuesto de la línea se llena con el del proveedor de la orden.
- Si se cambia el proveedor de la orden, se toman los impuestos del nuevo proveedor.
- El impuesto de la línea se puede cambiar a mano; cambiar la cantidad no lo reinicia.
- La factura creada desde la orden conserva el impuesto de la orden.
- Las órdenes que crean las reglas de reabastecimiento también toman el impuesto del proveedor.
- Si el proveedor tiene posición fiscal, se aplica sobre el impuesto resultante.

Si el producto tiene variantes, una línea de proveedor de la variante exacta tiene prioridad sobre la
del producto general. Las líneas fuera de sus fechas de vigencia se ignoran.

## Casos que usan el impuesto del producto

En estos casos Odoo calcula el impuesto por otro camino y la línea queda con los **Impuestos de proveedor
del producto**, como sin el módulo (no se rompe nada; el impuesto se puede ajustar a mano):

- Órdenes creadas desde un **acuerdo de compra o licitación** (módulo *purchase_requisition*).
- Órdenes de **servicios comprados automáticamente al venderlos** (módulo *sale_purchase*).
- Facturas de proveedor capturadas **sin orden de compra**.
- Otro módulo que cree la orden **pasando los impuestos explícitamente**, o sin proveedor y asignándolo
  después por código.

Los impuestos **incluidos en el precio** no se recomiendan aquí: el precio del proveedor se ajusta con los
impuestos del producto. Los impuestos de la localización mexicana no son incluidos en el precio.

