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


# ==========================================================
# VALIDATION
# ==========================================================
def validate_filters(filters):
    if "from_date" not in filters or "to_date" not in filters:
        frappe.throw(_("Please select From Date and To Date"))

    if getdate(filters["to_date"]) < getdate(filters["from_date"]):
        frappe.throw(_("To Date must be greater than From Date"))

    valid_periods = ["Monthly", "Quarterly", "Half Yearly", "Yearly"]
    if filters.get("period") not in valid_periods:
        frappe.throw(_("Invalid Period"))


# ==========================================================
# PERIOD GENERATION
# ==========================================================
def get_period_date_ranges(period, from_date, to_date):
    from_date, to_date = getdate(from_date), getdate(to_date)

    steps = {"Monthly": 1, "Quarterly": 3, "Half Yearly": 6, "Yearly": 12}
    step = steps.get(period, 1)

    periods = []
    current = from_date

    while current <= to_date:
        end = add_months(current, step) - relativedelta(days=1)
        if end > to_date:
            end = to_date

        periods.append({
            "key": current.strftime("%b_%Y"),
            "label": current.strftime("%b %Y"),
            "from_date": current,
            "to_date": end
        })

        current = add_months(current, step)

    return periods


def add_months(date, months):
    return date + relativedelta(months=months)


# ==========================================================
# COLUMNS
# ==========================================================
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


# ==========================================================
# SQL DATA AGGREGATION
# ==========================================================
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

    # Period SQL chunks
    period_sql = []
    for i, p in enumerate(period_list):
        period_sql.append(
            f"SUM(CASE WHEN si.posting_date BETWEEN %(p_from_{i})s AND %(p_to_{i})s "
            f"THEN {value_expr} ELSE 0 END) AS `{p['key']}`"
        )
        params[f"p_from_{i}"] = p["from_date"]
        params[f"p_to_{i}"] = p["to_date"]

    period_sql_str = ", ".join(period_sql)

    sql = f"""
        SELECT
            c.customer_group AS customer_group,
            c.custom_sub_group AS custom_sub_group,
            {period_sql_str},
            SUM({value_expr}) AS total
        FROM `tabSales Invoice Item` si_item
        JOIN `tabSales Invoice` si ON si.name = si_item.parent
        JOIN `tabCustomer` c ON si.customer = c.name
        WHERE {" AND ".join(conditions)}
        GROUP BY c.customer_group, c.custom_sub_group
        ORDER BY c.customer_group, c.custom_sub_group
    """

    rows = frappe.db.sql(sql, params, as_dict=True)

    # Ensure all fields exist
    for row in rows:
        for p in period_list:
            row[p["key"]] = row.get(p["key"], 0.0)
        row["total"] = row.get("total", 0.0)

    return rows


# ==========================================================
# BUILD TREE STRUCTURE
# ==========================================================
def build_hierarchical_rows(agg_rows, period_list):
    data = []
    structure = {}

    for r in agg_rows:
        cg = r.get("customer_group") or _("Undefined")
        sg = r.get("custom_sub_group") or _("(No Sub Group)")

        structure.setdefault(cg, {})
        structure[cg].setdefault(sg, {})

        structure[cg][sg]["periods"] = {
            p["key"]: r.get(p["key"], 0.0) for p in period_list
        }
        structure[cg][sg]["total"] = r.get("total", 0.0)

    for cg, subgroups in structure.items():
        total_group = sum(v["total"] for v in subgroups.values())

        group_row = {
            "customer_group": cg,
            "custom_sub_group": "",
            "total": total_group,
            "indent": 0
        }

        for p in period_list:
            group_row[p["key"]] = sum(
                sg["periods"][p["key"]] for sg in subgroups.values()
            )

        data.append(group_row)

        # Add sub-group rows
        for sg, values in subgroups.items():
            row = {
                "customer_group": "",
                "custom_sub_group": sg,
                "total": values["total"],
                "indent": 1
            }

            for p in period_list:
                row[p["key"]] = values["periods"][p["key"]]

            data.append(row)

    return data


# ==========================================================
# CHART DATA
# ==========================================================
def get_chart_data(filters, columns, data, period_list):
    labels = [p["label"] for p in period_list]

    totals = [
        sum(row.get(p["key"], 0) for row in data)
        for p in period_list
    ]

    return {
        "data": {
            "labels": labels,
            "datasets": [
                {"name": _("Sales"), "values": totals}
            ]
        },
        "type": "bar"
    }
