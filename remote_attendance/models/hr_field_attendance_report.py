import io
import unicodedata
from collections import defaultdict
from datetime import datetime, timedelta

import pytz
import xlsxwriter

from odoo import _, api, fields, models
from odoo.exceptions import AccessError, UserError

MAX_DAYS = 366
# Minutes after the start of the day that still count as on time (remote_attendance.late_minutes).
DEFAULT_LATE_MINUTES = 10
WEEKDAYS = ['Lu', 'Ma', 'Mi', 'Ju', 'Vi', 'Sá', 'Do']
CODES = {
    'A': "Asistencia",
    'R': "Retardo",
    'F': "Falta",
    'V': "Vacaciones",
    'P': "Permiso",
    'I': "Incapacidad",
}
LUNCH_CODES = {
    'LO': "Comida a tiempo",
    'TT': "Tardó más del tiempo de comida",
    'IA': "Salió a comer y no ha regresado",
}


def plain(text):
    return unicodedata.normalize('NFKD', text or '').encode('ascii', 'ignore').decode().lower()


class HrFieldAttendanceReport(models.AbstractModel):
    """Daily attendance grid (person × day) with absences, lateness and hours, for up to a year."""
    _name = 'hr.field.attendance.report'
    _description = "Reporte de asistencia"

    def _check_access(self):
        user = self.env.user
        if not user.has_group('remote_attendance.group_field_operations'):
            raise AccessError(_("Solo el grupo Operaciones de campo puede ver y exportar el reporte."))

    @api.model
    def _dates(self, date_from, date_to):
        start = fields.Date.to_date(date_from) or fields.Date.context_today(self)
        end = fields.Date.to_date(date_to) or start
        if end < start:
            start, end = end, start
        if (end - start).days + 1 > MAX_DAYS:
            raise UserError(_("El reporte abarca como máximo un año (%s días).", MAX_DAYS))
        return [start + timedelta(days=i) for i in range((end - start).days + 1)]

    @api.model
    def _employees(self, filters):
        companies = self.env.user.company_ids
        domain = [('field_role', '!=', 'office'), ('company_id', 'in', companies.ids)]
        if filters.get('company_id'):
            domain.append(('company_id', '=', int(filters['company_id'])))
        if filters.get('department_id'):
            domain.append(('department_id', 'child_of', int(filters['department_id'])))
        scope = filters.get('scope')
        if scope == 'field':
            domain.append(('field_role', 'in', ('supervisor', 'worker')))
        elif scope == 'office':
            domain.append(('field_role', 'in', (False, 'staff')))
        if filters.get('supervisor_id'):
            supervisor = int(filters['supervisor_id'])
            domain += ['|', ('field_supervisor_id', '=', supervisor), ('id', '=', supervisor)]
        search = (filters.get('search') or '').strip()
        if search:
            names = ['name', 'barcode', 'job_title', 'department_id.name']
            if 'registration_number' in self.env['hr.employee']._fields:
                names.append('registration_number')
            domain += ['|'] * (len(names) - 1) + [(name, 'ilike', search) for name in names]
        return self.env['hr.employee'].sudo().search(domain, order='name')

    @api.model
    def _workdays(self, employee):
        """Weekdays (0 = Monday) the employee works, from their working schedule; Monday to Saturday without one."""
        calendar = employee.resource_calendar_id
        days = {int(a.dayofweek) for a in calendar.attendance_ids if not a.display_type} if calendar else set()
        return days or {0, 1, 2, 3, 4, 5}

    @api.model
    def _start_hour(self, employee, weekday, schedule):
        calendar = employee.resource_calendar_id
        hours = [a.hour_from for a in calendar.attendance_ids
                 if not a.display_type and int(a.dayofweek) == weekday] if calendar else []
        return min(hours) if hours else schedule['day_start']

    @api.model
    def _leaves(self, employees, days):
        """{(employee id, day): code} from validated time off, when the Time Off app is installed."""
        result = {}
        if 'hr.leave' not in self.env or not employees:
            return result
        start = datetime.combine(days[0], datetime.min.time())
        end = datetime.combine(days[-1], datetime.max.time())
        leaves = self.env['hr.leave'].sudo().search([
            ('employee_id', 'in', employees.ids), ('state', '=', 'validate'),
            ('date_from', '<=', end), ('date_to', '>=', start),
        ])
        for leave in leaves:
            leave_type = leave.holiday_status_id
            # The "Vacaciones e incapacidades (LFT)" module says the letter of each type; otherwise, by its name.
            code = leave_type.attendance_code if 'attendance_code' in leave_type._fields else False
            if not code:
                name = plain(leave_type.name)
                code = 'V' if 'vacac' in name else 'I' if 'incap' in name else 'P'
            tz = pytz.timezone(leave.employee_id._field_tz() or 'UTC')
            first = pytz.utc.localize(leave.date_from).astimezone(tz).date()
            last = pytz.utc.localize(leave.date_to).astimezone(tz).date()
            day = max(first, days[0])
            while day <= min(last, days[-1]):
                result[(leave.employee_id.id, day)] = code
                day += timedelta(days=1)
        return result

    @api.model
    def _compute(self, filters):
        self._check_access()
        days = self._dates(filters.get('date_from'), filters.get('date_to'))
        employees = self._employees(filters)
        Attendance = self.env['hr.attendance'].sudo()
        schedule = Attendance._field_schedule()
        use_projects = self.env['hr.field.service']._use_projects()
        late_minutes = int(schedule.get('late_minutes', DEFAULT_LATE_MINUTES))
        attendances = Attendance.search([
            ('employee_id', 'in', employees.ids),
            ('field_date', '>=', days[0]), ('field_date', '<=', days[-1]),
            ('field_state', '!=', 'rejected'),
        ], order='check_in')
        by_day = defaultdict(lambda: Attendance.browse())
        for attendance in attendances:
            by_day[(attendance.employee_id.id, attendance.field_date)] |= attendance
        leaves = self._leaves(employees, days)
        today = fields.Date.context_today(self)
        rows = []
        kpis = dict.fromkeys(('A', 'R', 'F', 'V', 'P', 'I', 'flags'), 0)
        for employee in employees:
            tz = pytz.timezone(employee._field_tz() or 'UTC')
            workdays = self._workdays(employee)
            crew = employee.field_role in ('supervisor', 'worker')
            # No absences before the person joined.
            hired_on = next((employee[name] for name in ('lft_hire_date', 'first_contract_date')
                             if name in employee._fields and employee[name]), None) or employee.create_date.date()
            cells, totals = [], dict.fromkeys(('A', 'R', 'F', 'V', 'P', 'I'), 0)
            totals.update(hours=0.0, overtime=0.0)
            for day in days:
                marks = by_day.get((employee.id, day))
                cell = {'code': '', 'flag': False, 'hours': 0.0, 'in': '', 'out': '',
                        'lunch_out': '', 'lunch_in': '', 'lunch': ''}
                if marks:
                    first_in = pytz.utc.localize(marks[0].check_in).astimezone(tz)
                    start = self._start_hour(employee, day.weekday(), schedule)
                    limit = datetime.combine(day, datetime.min.time()) + timedelta(hours=start, minutes=late_minutes)
                    cell['code'] = 'R' if first_in.replace(tzinfo=None) > limit else 'A'
                    if cell['code'] == 'R' and (employee.id, day) in leaves:
                        # Approved permission that day (for example, to arrive later): not a late arrival.
                        cell['code'] = 'A'
                    cell['in'] = first_in.strftime('%H:%M')
                    cell.update(self._four_marks(marks, tz, schedule))
                    regular = sum(marks.mapped('field_regular_hours'))
                    overtime = sum(a.field_overtime_hours for a in marks
                                   if a.field_overtime_state == 'approved' or not crew)
                    cell['hours'] = round(regular + overtime, 2)
                    # Orange dot: something to check (in review, no exit, field day without project).
                    cell['flag'] = any(
                        a.field_state == 'review'
                        or (not a.check_out and day < today)
                        or (a.check_out and crew and use_projects
                            and not (a.field_project_id or a.field_allocation_ids))
                        for a in marks)
                    totals['A'] += 1
                    totals['R'] += cell['code'] == 'R'
                    totals['hours'] += regular
                    totals['overtime'] += overtime
                elif (employee.id, day) in leaves:
                    cell['code'] = leaves[(employee.id, day)]
                    totals[cell['code']] += 1
                elif day.weekday() in workdays and day < today and day >= hired_on:
                    cell['code'] = 'F'
                    totals['F'] += 1
                cells.append(cell)
            for key in ('A', 'R', 'F', 'V', 'P', 'I'):
                kpis[key] += totals[key]
            kpis['flags'] += sum(1 for c in cells if c['flag'])
            totals['hours'] = round(totals['hours'], 2)
            totals['overtime'] = round(totals['overtime'], 2)
            rows.append({
                'id': employee.id,
                'name': employee.name,
                'key': employee.field_key or '',
                'job': employee.job_title or employee.job_id.name or '',
                'department': employee.department_id.name or '',
                'company': employee.company_id.name or '',
                'cells': cells,
                'totals': totals,
            })
        return days, rows, kpis

    @api.model
    def _four_marks(self, marks, tz, schedule):
        """Exit of the day, lunch exit and return of one person's attendances of a day (oldest first)."""
        def local(moment):
            return pytz.utc.localize(moment).astimezone(tz).strftime('%H:%M') if moment else ''
        lunch_out = lunch_in = None
        if len(marks) >= 2:
            lunch_out, lunch_in = marks[0].check_out, marks[1].check_in
        elif marks[0].field_out_kind == 'lunch':
            lunch_out = marks[0].check_out
        last = marks[-1]
        out = last.check_out if last.check_out and last.check_out != lunch_out else None
        lunch = ''
        if lunch_out and lunch_in:
            took = (lunch_in - lunch_out).total_seconds() / 3600
            lunch = 'TT' if took > schedule['lunch_hours'] + 1 / 120 else 'LO'  # half a minute of rounding
        elif lunch_out:
            lunch = 'IA'
        return {'out': local(out), 'lunch_out': local(lunch_out), 'lunch_in': local(lunch_in), 'lunch': lunch}

    @api.model
    def _day_header(self, days):
        return [{'date': fields.Date.to_string(d), 'label': d.strftime('%d/%m'), 'weekday': WEEKDAYS[d.weekday()],
                 'weekend': d.weekday() >= 5} for d in days]

    @api.model
    def get_report(self, filters=None, offset=0, limit=50):
        filters = filters or {}
        days, rows, kpis = self._compute(filters)
        grand = {key: sum(r['totals'][key] for r in rows) for key in ('A', 'R', 'F', 'V', 'P', 'I')}
        grand['hours'] = round(sum(r['totals']['hours'] for r in rows), 2)
        grand['overtime'] = round(sum(r['totals']['overtime'] for r in rows), 2)
        day_totals = [{
            'present': sum(1 for r in rows if r['cells'][i]['code'] in ('A', 'R')),
            'absent': sum(1 for r in rows if r['cells'][i]['code'] == 'F'),
        } for i in range(len(days))]
        return {
            'days': self._day_header(days),
            'rows': rows[offset:offset + limit],
            'count': len(rows),
            'kpis': dict(kpis, employees=len(rows)),
            'totals': grand,
            'day_totals': day_totals,
            'codes': CODES,
            'lunch_codes': LUNCH_CODES,
            'companies': [{'id': c.id, 'name': c.name} for c in self.env.user.company_ids],
            'departments': [{'id': d.id, 'name': d.complete_name, 'company_id': d.company_id.id,
                             'company': d.company_id.name or ''} for d in self.env['hr.department'].sudo().search(
                [('company_id', 'in', self.env.user.company_ids.ids + [False])]).sorted('complete_name')],
            'supervisors': [{'id': e.id, 'name': e.name} for e in self.env['hr.employee'].sudo().search(
                [('field_role', '=', 'supervisor'), ('company_id', 'in', self.env.user.company_ids.ids)], order='name')],
        }

    @api.model
    def _hours_text(self, value):
        minutes = int(round((value or 0) * 60))
        return f"{minutes // 60:02d}:{minutes % 60:02d}"

    @api.model
    def excel_file(self, filters):
        days, rows, kpis = self._compute(filters)
        output = io.BytesIO()
        # Names typed in Odoo are written as text, never as formulas.
        book = xlsxwriter.Workbook(output, {'in_memory': True, 'strings_to_formulas': False})
        bold = book.add_format({'bold': True})
        head = book.add_format({'bold': True, 'bg_color': '#EEF2F6', 'border': 1, 'align': 'center', 'valign': 'vcenter',
                                'text_wrap': True})
        center = book.add_format({'align': 'center', 'border': 1})
        colors = {'A': '#E5F4E4', 'R': '#F9EEDA', 'F': '#FBEBEB', 'V': '#E7F1FB', 'P': '#EFEDFF', 'I': '#F9ECE7'}
        code_formats = {code: book.add_format({'align': 'center', 'border': 1, 'bg_color': color})
                        for code, color in colors.items()}
        sheet = book.add_worksheet("Asistencia")
        sheet.write(0, 0, _("Reporte de asistencia del %s al %s", days[0].strftime('%d/%m/%Y'),
                            days[-1].strftime('%d/%m/%Y')), bold)
        sheet.write(1, 0, " · ".join(f"{code} = {name}" for code, name in CODES.items()))
        header = ["No. Empleado", "Nombre", "Puesto", "Departamento", "Empresa"]
        header += [f"{WEEKDAYS[d.weekday()]}\n{d.strftime('%d/%m')}" for d in days]
        header += ["Asistencias", "Retardos", "Faltas", "Vacaciones", "Permisos", "Incapacidades", "Horas", "Horas extra"]
        sheet.write_row(3, 0, header, head)
        sheet.set_row(3, 30)
        for r, row in enumerate(rows, start=4):
            sheet.write_row(r, 0, [row['key'], row['name'], row['job'], row['department'], row['company']])
            for c, cell in enumerate(row['cells'], start=5):
                sheet.write(r, c, cell['code'], code_formats.get(cell['code'], center))
            t = row['totals']
            col = 5 + len(days)
            sheet.write_row(r, col, [t['A'], t['R'], t['F'], t['V'], t['P'], t['I']], center)
            sheet.write(r, col + 6, self._hours_text(t['hours']), center)
            sheet.write(r, col + 7, self._hours_text(t['overtime']), center)
        sheet.set_column(0, 0, 11)
        sheet.set_column(1, 1, 32)
        sheet.set_column(2, 4, 20)
        sheet.set_column(5, 4 + len(days), 6)
        sheet.set_column(5 + len(days), 12 + len(days), 11)
        sheet.freeze_panes(4, 2)

        # The four marks of each day: entrance, lunch exit, lunch return and exit.
        detail = book.add_worksheet("Entradas y salidas")
        detail.write_row(0, 0, ["Fecha", "No. Empleado", "Nombre", "Área", "Entrada", "Salida a comer",
                                "Regreso de comer", "Salida", "Código", "Comida", "Horas"], head)
        line = 1
        for row in rows:
            for d, cell in zip(days, row['cells']):
                if cell['code']:
                    detail.write_row(line, 0, [d.strftime('%d/%m/%Y'), row['key'], row['name'], row['department'],
                                               self._ampm(cell['in']), self._ampm(cell['lunch_out']),
                                               self._ampm(cell['lunch_in']), self._ampm(cell['out']),
                                               cell['code'], cell['lunch'],
                                               self._hours_text(cell['hours']) if cell['hours'] else ''])
                    line += 1
        detail.write(line + 1, 0, " · ".join(f"{c} = {n}" for c, n in list(CODES.items()) + list(LUNCH_CODES.items())))
        detail.set_column(0, 1, 12)
        detail.set_column(2, 2, 32)
        detail.set_column(3, 3, 20)
        detail.set_column(4, 7, 14)
        detail.set_column(8, 10, 9)
        detail.freeze_panes(1, 3)

        self._excel_daily_sheet(book, days, rows)
        book.close()
        return output.getvalue(), f"Asistencia {days[0]:%Y-%m-%d} al {days[-1]:%Y-%m-%d}.xlsx"


    @api.model
    def _excel_daily_sheet(self, book, days, rows):
        """Daily sheet as the one people fill by hand: folio, name and, under each date, entrance, lunch exit,
        lunch return and exit. Late entrances in red, long or unfinished lunches in orange."""
        sheet = book.add_worksheet("Horarios")
        base = {'border': 1, 'align': 'center', 'valign': 'vcenter'}
        fmt = lambda **kw: book.add_format(dict(base, **kw))
        head = fmt(bold=True, bg_color='#D9E1F2', text_wrap=True)
        date_head = fmt(bold=True, bg_color='#BDD7EE', num_format='@')
        folio = fmt()
        name = fmt(align='left')
        on_time = fmt(bg_color='#E2EFDA')
        late = fmt(bg_color='#FCE4E4', font_color='#C00000', bold=True)
        lunch = fmt()
        lunch_late = fmt(bg_color='#FFF2CC', font_color='#C65911', bold=True)
        missing = fmt(font_color='#A6A6A6')
        absence = {code: fmt(bg_color=color, font_color=font, bold=True) for code, color, font in (
            ('F', '#FBEBEB', '#C00000'), ('V', '#E7F1FB', '#1565C0'),
            ('P', '#EFEDFF', '#6A4FBF'), ('I', '#F9ECE7', '#AD1457'))}
        sheet.write(0, 0, _("Horarios del %s al %s", days[0].strftime('%d/%m/%Y'), days[-1].strftime('%d/%m/%Y')),
                    book.add_format({'bold': True, 'font_size': 13}))
        sheet.write(1, 0, "Rojo = retardo · Naranja = tardó más en comer o no ha regresado · --:-- = sin marca")
        sheet.merge_range(2, 0, 3, 0, "FOLIO", head)
        sheet.merge_range(2, 1, 3, 1, "NOMBRE", head)
        for i, d in enumerate(days):
            col = 2 + i * 4
            sheet.merge_range(2, col, 2, col + 3, f"{WEEKDAYS[d.weekday()]} {d.strftime('%d/%m/%Y')}", date_head)
            sheet.write_row(3, col, ["ENTRADA", "SALIDA A COMER", "REGRESO DE COMER", "SALIDA"], head)
        sheet.set_row(3, 30)
        for r, row in enumerate(rows, start=4):
            sheet.write_string(r, 0, row['key'] or '', folio)
            sheet.write(r, 1, row['name'], name)
            for i, cell in enumerate(row['cells']):
                col = 2 + i * 4
                code = cell['code']
                if code in absence:
                    sheet.merge_range(r, col, r, col + 3, CODES[code].upper(), absence[code])
                elif not cell['in']:
                    for c in range(col, col + 4):
                        sheet.write_blank(r, c, None, folio)
                else:
                    sheet.write(r, col, self._ampm(cell['in']), late if code == 'R' else on_time)
                    sheet.write(r, col + 1, self._ampm(cell['lunch_out']) or '--:--',
                                lunch if cell['lunch_out'] else missing)
                    if cell['lunch_in']:
                        sheet.write(r, col + 2, self._ampm(cell['lunch_in']),
                                    lunch_late if cell['lunch'] == 'TT' else lunch)
                    elif cell['lunch_out']:
                        sheet.write(r, col + 2, "Sin regreso", lunch_late)
                    else:
                        sheet.write(r, col + 2, '--:--', missing)
                    sheet.write(r, col + 3, self._ampm(cell['out']) or '--:--', lunch if cell['out'] else missing)
        sheet.set_column(0, 0, 8)
        sheet.set_column(1, 1, 40)
        sheet.set_column(2, 1 + len(days) * 4, 13)
        sheet.freeze_panes(4, 2)
        # Printable as it is: landscape, as wide as the page, headers on every page.
        sheet.set_landscape()
        sheet.set_paper(1)
        sheet.fit_to_pages(1, 0)
        sheet.repeat_rows(2, 3)
        sheet.activate()

    @api.model
    def _ampm(self, hhmm):
        """'13:05' -> '01:05 p. m.', as the entrance/exit sheets people already use."""
        if not hhmm:
            return ''
        hour, minute = map(int, hhmm.split(':'))
        return f"{(hour % 12) or 12:02d}:{minute:02d} {'a. m.' if hour < 12 else 'p. m.'}"


class IrActionsReport(models.Model):
    _inherit = 'ir.actions.report'

    def _get_rendering_context_model(self, report):
        # Model names must be lowercase, so 'report.remote_attendance...' cannot exist.
        if report.report_name == 'remote_attendance.attendance_report_pdf':
            return self.env['report.remote_attendance.attendance_report_pdf']
        return super()._get_rendering_context_model(report)


class ReportFieldAttendance(models.AbstractModel):
    _name = 'report.remote_attendance.attendance_report_pdf'
    _description = "Reporte de asistencia (PDF)"

    @api.model
    def _get_report_values(self, docids, data=None):
        filters = (data or {}).get('filters') or {}
        Report = self.env['hr.field.attendance.report']
        days, rows, kpis = Report._compute(filters)
        # A whole month fits on a landscape page; longer periods print the totals only.
        detailed = len(days) <= 31
        return {
            'days': Report._day_header(days) if detailed else [],
            'rows': rows,
            'kpis': dict(kpis, employees=len(rows)),
            'detailed': detailed,
            'date_from': days[0].strftime('%d/%m/%Y'),
            'date_to': days[-1].strftime('%d/%m/%Y'),
            'codes': CODES,
            'hours_text': Report._hours_text,
            'company': self.env.company,
        }
