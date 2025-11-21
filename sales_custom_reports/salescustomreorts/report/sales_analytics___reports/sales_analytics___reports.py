from __future__ import unicode_literals
import frappe
from frappe import _
from frappe.utils import getdate
from dateutil.relativedelta import relativedelta


def execute(filters=None):
    if not filters:
        filters = {}

    validate_filters(filters)

    period_list = get_period_date_ranges(
        filters.get("period", "Monthly"),
        filters["from_date"],
        filters["to_date"]
    )

    columns = get_columns(period_list)
    agg_rows = get_aggregated_rows(filters, period_list)
    data = build_hierarchical_rows(agg_rows, period_list)
    chart = get_chart_data(filters, columns, data, period_list)

    return columns, data, None, chart


def validate_filters(filters):
    if "from_date" not in filters or "to_date" not in filters:
        frappe.throw(_("Please select From Date and To Date"))

    if getdate(filters["to_date"]) < getdate(filters["from_date"]):
        frappe.throw(_("To Date must be greater than From Date"))


def get_period_date_ranges(period, from_date, to_date):
    from_date, to_date = getdate(from_date), getdate(to_date)

    steps = {
        "Monthly": 1,
        "Quarterly": 3,
        "Half Yearly": 6,
        "Yearly": 12
    }

    months = steps.get(period, 1)
    periods = []

    current = from_date
    while current <= to_date:
        end = current + relativedelta(months=months) - relativedelta(days=1)
        if end > to_date:
            end = to_date

        periods.append({
            "key": current.strftime("%b_%Y"),
            "label": current.strftime("%b %Y"),
            "from_date": current,
            "to_date": end
        })

        current = current + relativedelta(months=months)

    return periods


def get_columns(period_list):
    columns = [
        {"label": _("Customer Group"), "fieldname": "customer_group", "width": 200},
        {"label": _("Sub Group"), "fieldname": "custom_sub_group", "width": 180},
    ]

    for p in period_list:
        columns.append({
            "label": p["label"],
            "fieldname": p["key"],
            "fieldtype": "Float",
            "width": 120
        })

    columns.append({
        "label": _("Total"),
        "fieldname": "total",
        "fieldtype": "Float",
        "width": 140
    })

    return columns


def get_aggregated_rows(filters, period_list):
    value_quantity = filters.get("value_quantity", "Value")
    value_expr = "si_item.amount" if value_quantity == "Value" else "si_item.qty"

    params = {
        "from_date": filters["from_date"],
        "to_date": filters["to_date"]
    }

    conditions = ["si.docstatus = 1"]
    conditions.append("si.posting_date BETWEEN %(from_date)s AND %(to_date)s")

    if filters.get("company"):
        conditions.append("si.company = %(company)s")
        params["company"] = filters["company"]

    period_sql = []
    for i, p in enumerate(period_list):
        period_sql.append(
            f"SUM(CASE WHEN si.posting_date BETWEEN %(p_from_{i})s AND %(p_to_{i})s "
            f"THEN {value_expr} ELSE 0 END) AS `{p['key']}`"
        )
        params[f"p_from_{i}"] = p["from_date"]
        params[f"p_to_{i}"] = p["to_date"]

    sql = f"""
        SELECT
            c.customer_group,
            c.custom_sub_group,
            {", ".join(period_sql)},
            SUM({value_expr}) AS total
        FROM `tabSales Invoice Item` si_item
        JOIN `tabSales Invoice` si ON si.name = si_item.parent
        JOIN `tabCustomer` c ON si.customer = c.name
        WHERE {" AND ".join(conditions)}
        GROUP BY c.customer_group, c.custom_sub_group
        ORDER BY c.customer_group, c.custom_sub_group
    """

    rows = frappe.db.sql(sql, params, as_dict=True)

    for r in rows:
        for p in period_list:
            r[p["key"]] = r.get(p["key"], 0.0)
        r["total"] = r.get("total", 0.0)

    return rows


def build_hierarchical_rows(agg_rows, period_list):
    data = []
    nested = {}

    for r in agg_rows:
        cg = r.get("customer_group") or _("Undefined")
        sg = r.get("custom_sub_group") or _("(No Sub Group)")

        nested.setdefault(cg, {})
        nested[cg].setdefault(sg, {})

        nested[cg][sg]["periods"] = {p["key"]: r[p["key"]] for p in period_list}
        nested[cg][sg]["total"] = r["total"]

    for cg, subgroups in nested.items():
        group_total = sum(sg["total"] for sg in subgroups.values())

        group_row = {
            "customer_group": cg,
            "custom_sub_group": "",
            "total": group_total,
            "indent": 0,
        }

        for p in period_list:
            group_row[p["key"]] = sum(sg["periods"][p["key"]] for sg in subgroups.values())

        data.append(group_row)

        for sg, details in subgroups.items():
            row = {
                "customer_group": "",
                "custom_sub_group": sg,
                "total": details["total"],
                "indent": 1,
            }

            for p in period_list:
                row[p["key"]] = details["periods"][p["key"]]

            data.append(row)

    return data


def get_chart_data(filters, columns, data, period_list):
    labels = [p["label"] for p in period_list]
    totals = [sum(row.get(p["key"], 0) for row in data) for p in period_list]

    return {
        "data": {
            "labels": labels,
            "datasets": [
                {
                    "name": _("Sales"),
                    "values": totals
                }
            ]
        },
        "type": "bar"
    }
