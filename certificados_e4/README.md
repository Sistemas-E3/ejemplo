# Certificados grúas viajeras (`certificados_e4`)

Registro de las grúas viajeras con su certificado y una etiqueta con QR para pegar en cada grúa.
Quien escanea el QR ve, sin usuario de Odoo, si el certificado está **VIGENTE**, **POR VENCER** o **VENCIDO**,
los datos de la grúa y el certificado para abrirlo o descargarlo.

## Carga masiva

*Carga masiva*: subir los PDFs de los certificados (o un ZIP). De cada PDF se lee la tabla del certificado
(identificación, propietario, localización, No. de certificado, fechas, datos técnicos, reporte e inspector).

- La grúa se busca por su **identificación**; si no existe se crea, con el nombre corto del archivo
  (`NO CERT E4-1037 GV-15TON.pdf` → `GV-15TON`).
- La **planta** se busca por propietario + localización; si no existe se crea. El nombre se puede cambiar.
- Un certificado ya cargado (mismo No.) no se duplica. Uno más reciente renueva la grúa y actualiza sus datos.
- Al final muestra qué se creó, qué se renovó y qué PDF no se pudo leer. Leer cada PDF toma ~0.1 s;
  conviene subir de 100 a 200 por vez.

## Plantas

Vista principal, agrupada por cliente (propietario): una tarjeta por planta con su propietario y cuántas grúas tiene vigentes, por vencer, vencidas y
sin certificado. Dentro de la planta están sus grúas con su certificado y el botón para imprimir todas las etiquetas.

## Próximos vencimientos

Lista de grúas ordenada por vigencia y agrupada por mes, con días restantes. Por defecto muestra las vencidas
y las que vencen en los próximos 90 días.

## Uso manual

1. *Certificados grúas viajeras* › *Grúas viajeras* › **Nuevo**: nombre corto (ej. GV-15TON), identificación,
   marca del polipasto, capacidad nominal, voltaje, claro del puente, altura de izaje, propietario, área y localización.
   La empresa (E4) se toma de la empresa activa.
2. Pestaña **Certificados** › *Agregar línea*: No. de certificado (ej. E4-1037), fecha de inspección,
   reporte de inspección, prueba con carga, inspector y el PDF. La vigencia se llena sola (un año menos un día)
   y se puede cambiar.
3. Botón **Imprimir etiqueta QR** (o desde la lista, seleccionar varias › *Imprimir* › *Etiqueta QR de grúa*).
   La etiqueta mide 100 x 70 mm; conviene imprimirla en vinil laminado o placa.

El QR es fijo por grúa: al renovar solo se carga el certificado nuevo y la misma etiqueta muestra la vigencia
actualizada. Se toma como certificado actual el que vence más tarde. *Regenerar QR* (pestaña QR) invalida la etiqueta
impresa.

## Avisos

Una tarea diaria programa la actividad **Renovar certificado de grúa** al responsable cuando faltan
*Avisar con (días)* para el vencimiento (30 por defecto). Al cargar el certificado nuevo la actividad se cierra sola.

## Permisos

- *Certificados grúas viajeras / Consulta*: ve grúas y certificados e imprime etiquetas.
- *Certificados grúas viajeras / Administrador*: da de alta grúas y carga certificados.

Se asignan en *Ajustes › Usuarios*. Cada empresa ve solo sus grúas.

## Página pública

`/grua/<código>` muestra la vigencia y `/grua/<código>/certificado` entrega el PDF. El código es aleatorio
(no se puede adivinar) y la página no se indexa en buscadores.
