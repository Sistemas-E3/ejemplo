from . import controllers
from . import models

OLD_NAME = 'Remote_Attendance'
NEW_NAME = 'remote_attendance'


def _pre_init_adopt_old_module(env):
    """The module used to be called ``Remote_Attendance``. Where that one is installed, its records
    (clocks, faces, attendances, settings, menus...) pass to this one instead of being made twice."""
    cr = env.cr
    cr.execute("SELECT id FROM ir_module_module WHERE name = %s AND state IN ('installed', 'to upgrade', 'to remove')",
               [OLD_NAME])
    old = cr.fetchone()
    if not old:
        return
    cr.execute("SELECT id FROM ir_module_module WHERE name = %s", [NEW_NAME])
    new = cr.fetchone()
    cr.execute("""
        UPDATE ir_model_data
           SET module = %(new)s,
               name = replace(name, %(old_prefix)s, %(new_prefix)s)
         WHERE module = %(old)s
    """, {'old': OLD_NAME, 'new': NEW_NAME, 'old_prefix': OLD_NAME + '_', 'new_prefix': NEW_NAME + '_'})
    # Other modules that depended on the old name.
    cr.execute("UPDATE ir_module_module_dependency SET name = %s WHERE name = %s", [NEW_NAME, OLD_NAME])
    cr.execute("UPDATE ir_ui_view SET key = replace(key, %s, %s) WHERE key LIKE %s",
               [OLD_NAME + '.', NEW_NAME + '.', OLD_NAME + '.%'])
    cr.execute("""
        UPDATE ir_config_parameter SET key = replace(key, %s, %s)
         WHERE key LIKE %s AND replace(key, %s, %s) NOT IN (SELECT key FROM ir_config_parameter)
    """, [OLD_NAME + '.', NEW_NAME + '.', OLD_NAME + '.%', OLD_NAME + '.', NEW_NAME + '.'])
    if new:
        for table in ('ir_model_constraint', 'ir_model_relation'):
            cr.execute(f"UPDATE {table} SET module = %s WHERE module = %s", [new[0], old[0]])
    cr.execute("UPDATE ir_module_module SET state = 'uninstalled', latest_version = NULL WHERE id = %s", [old[0]])


def _post_init_fix_times(env):
    """Same fixes as the 18.0.1.31.0 migration, for a database that came from the old module."""
    Attendance = env['hr.attendance']
    employees = env['hr.employee'].with_context(active_test=False).search(
        [('tz', 'in', ('UTC', 'Etc/UTC', 'GMT', 'Etc/GMT'))])
    if employees:
        env.add_to_compute(Attendance._fields['field_date'], Attendance.search([('employee_id', 'in', employees.ids)]))
        Attendance.flush_model(['field_date'])
    env['hr.field.clock'].search([])._clock_fix_future_punches()
