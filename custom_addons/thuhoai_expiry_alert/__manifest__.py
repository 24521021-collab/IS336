{
    "name": "Thu Hoai Expiry Alert",
    "version": "18.0.1.0.0",
    "category": "Inventory",
    "summary": "Cảnh báo hàng cận date & xả hàng cho KHT, CH1, CH2",
    "depends": ["stock", "product", "product_expiry", "point_of_sale", "mail"],
    "data": [
        "security/ir.model.access.csv",
        "security/expiry_alert_rules.xml",
        "views/expiry_alert_views.xml",
    ],
    "installable": True,
    "application": False,
    "license": "LGPL-3",
}