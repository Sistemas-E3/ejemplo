# Vacaciones e incapacidades (LFT) — Odoo 19

Usa la app **Ausencias** de Odoo (Community o Enterprise). Recursos Humanos captura y aprueba; los empleados no
necesitan usuario.

## Instalar

1. Copiar `etres_vacaciones` junto a los demás módulos y actualizar la lista de aplicaciones.
2. Instalar **Vacaciones e incapacidades (LFT)** (instala Ausencias si no está).
3. Crea cuatro tipos de ausencia: **Vacaciones**, **Incapacidad**, **Permiso con goce de sueldo** y
   **Permiso sin goce de sueldo**. Todos los aprueba RH.

## Días de vacaciones

1. Ficha del empleado › pestaña **Vacaciones** › **Fecha de ingreso**.
2. **Calcular vacaciones** (o en la lista de empleados: seleccionar varios › Acción › *Calcular vacaciones por ley*).
   Crea las vacaciones del aniversario más reciente con los días del artículo 76 de la LFT:

   | Años | 1 | 2 | 3 | 4 | 5 | 6–10 | 11–15 | 16–20 | 21–25 | 26–30 | 31–35 |
   |---|---|---|---|---|---|---|---|---|---|---|---|
   | Días | 12 | 14 | 16 | 18 | 20 | 22 | 24 | 26 | 28 | 30 | 32 |

3. Los días **vencen al año**: un día antes del siguiente aniversario. Ese día se asignan solos los del año nuevo
   (tarea diaria *Vacaciones por ley*).
4. **Ajuste manual**: *Ver periodos y ajustar días* › abrir el periodo › **Días ya tomados antes**. Se restan de
   los días por ley. Para otra corrección, cambia directamente los días asignados. Todo queda en el historial.

En la ficha se ven los días por ley, los tomados, los restantes y cuándo vencen.

## Capturar una ausencia

*Ausencias › Gestión › Ausencias › Nuevo*: empleado, tipo y fechas › **Aprobar**.

- **Incapacidad**: folio del IMSS, tipo (enfermedad general, riesgo de trabajo o maternidad) y el documento adjunto.
- **Permisos**: por horas o días.
- Lo pendiente de aprobar está en *Ausencias › Gestión › Ausencias* con el filtro *Por aprobar*.

Una vez aprobada, el reporte de asistencia del módulo *Asistencias en campo* la muestra sola (V, I o P) en lugar de
falta.
