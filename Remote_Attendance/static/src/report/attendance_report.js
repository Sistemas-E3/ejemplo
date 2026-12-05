/** @odoo-module **/
import { Component, onWillStart, useState } from "@odoo/owl";
import { registry } from "@web/core/registry";
import { useService } from "@web/core/utils/hooks";
import { download } from "@web/core/network/download";

const PAGE_SIZE = 50;
const { DateTime } = luxon;

export class FieldAttendanceReport extends Component {
    static template = "Remote_Attendance.AttendanceReport";
    static props = ["*"];

    setup() {
        this.orm = useService("orm");
        this.action = useService("action");
        const today = DateTime.now().toISODate();
        this.state = useState({
            filters: {
                date_from: today,
                date_to: today,
                company_id: "",
                department_id: "",
                supervisor_id: "",
                scope: "",
                search: "",
            },
            page: 0,
            data: null,
            loading: false,
            showTimes: true,
            error: "",
        });
        onWillStart(() => this.load());
    }

    get pageCount() {
        return this.state.data ? Math.max(1, Math.ceil(this.state.data.count / PAGE_SIZE)) : 1;
    }

    async load() {
        this.state.loading = true;
        this.state.error = "";
        try {
            this.state.data = await this.orm.call("hr.field.attendance.report", "get_report", [], {
                filters: this.state.filters,
                offset: this.state.page * PAGE_SIZE,
                limit: PAGE_SIZE,
            });
        } catch (e) {
            this.state.error = e.data?.message || e.message || String(e);
        } finally {
            this.state.loading = false;
        }
    }

    reload() {
        this.state.page = 0;
        return this.load();
    }

    /**
     * Departments offered in the filter. With a company selected, only that company's departments (and the
     * ones without company) are listed. With "Todas las empresas", names repeated across companies get the
     * company name so each entry can be told apart.
     */
    get departments() {
        const all = this.state.data?.departments || [];
        const companyId = Number(this.state.filters.company_id) || 0;
        if (companyId) {
            return all.filter((d) => !d.company_id || d.company_id === companyId)
                .map((d) => ({ ...d, label: d.name }));
        }
        const repeated = {};
        for (const d of all) {
            repeated[d.name] = (repeated[d.name] || 0) + 1;
        }
        return all
            .map((d) => ({ ...d, label: repeated[d.name] > 1 && d.company ? `${d.name} (${d.company})` : d.name }))
            .sort((a, b) => a.label.localeCompare(b.label));
    }

    onFilter(field, ev) {
        this.state.filters[field] = ev.target.value;
        if (field === "company_id") {
            // The chosen department may belong to another company: start over with all departments.
            this.state.filters.department_id = "";
        }
        return this.reload();
    }

    toggleTimes(ev) {
        this.state.showTimes = ev.target.checked;
    }

    onSearch(ev) {
        if (ev.key === "Enter") {
            this.state.filters.search = ev.target.value;
            return this.reload();
        }
    }

    preset(kind) {
        const now = DateTime.now();
        let from = now;
        let to = now;
        if (kind === "yesterday") {
            from = to = now.minus({ days: 1 });
        } else if (kind === "week") {
            from = now.startOf("week");
        } else if (kind === "month") {
            from = now.startOf("month");
        } else if (kind === "last_month") {
            from = now.minus({ months: 1 }).startOf("month");
            to = now.minus({ months: 1 }).endOf("month");
        } else if (kind === "year") {
            from = now.minus({ years: 1 }).plus({ days: 1 });
        }
        this.state.filters.date_from = from.toISODate();
        this.state.filters.date_to = to.toISODate();
        return this.reload();
    }

    goPage(page) {
        this.state.page = Math.min(Math.max(page, 0), this.pageCount - 1);
        return this.load();
    }

    hours(value) {
        const minutes = Math.round((value || 0) * 60);
        return `${String(Math.floor(minutes / 60)).padStart(2, "0")}:${String(minutes % 60).padStart(2, "0")}`;
    }

    cellTitle(row, cell, day) {
        const parts = [`${row.name} · ${day.weekday} ${day.label}`];
        if (cell.code) {
            parts.push(this.state.data.codes[cell.code]);
        }
        if (cell.in) {
            parts.push(`Entrada ${cell.in}` + (cell.out ? ` · Salida ${cell.out}` : " · sin salida"));
            if (cell.lunch_out) {
                parts.push(`Comida ${cell.lunch_out}` + (cell.lunch_in ? ` a ${cell.lunch_in}` : " (no ha regresado)")
                    + (cell.lunch === "TT" ? " · tardó más" : ""));
            }
            parts.push(`Horas ${this.hours(cell.hours)}`);
        }
        if (cell.flag) {
            parts.push("Revisar: en revisión, sin salida o sin proyecto");
        }
        return parts.join("\n");
    }

    async exportExcel() {
        await download({
            url: "/campo/reporte-asistencia/excel",
            data: { filters: JSON.stringify(this.state.filters) },
        });
    }

    exportPdf() {
        return this.action.doAction({
            type: "ir.actions.report",
            report_type: "qweb-pdf",
            report_name: "Remote_Attendance.attendance_report_pdf",
            report_file: "Remote_Attendance.attendance_report_pdf",
            data: { filters: { ...this.state.filters } },
        });
    }
}

registry.category("actions").add("remote_attendance_report", FieldAttendanceReport);
