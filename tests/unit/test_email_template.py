"""Unit tests for analytics/email_reporter.py HTML generation."""
from __future__ import annotations

from analytics import email_reporter


METRICS = {
    "daily": {"revenue": 1000, "bookings": 2, "deposits_verified": 1, "conversion_rate": 50},
    "weekly": {"revenue": 5000, "bookings": 8, "deposits_verified": 5, "conversion_rate": 62},
    "monthly": {"revenue": 12000, "bookings": 20, "deposits_verified": 11, "conversion_rate": 55},
    "charts_data": {
        "languages": {"English": 4, "German": 2},
        "cefr": {"A1": 1, "B1": 3},
    },
}


def _insights(**overrides):
    insights = {
        "executive_summary": "ملخص تنفيذي",
        "future_predictions": "توقع إيجابي",
        "department_insights": {
            "c_level": "إدارة",
            "sales": "مبيعات",
            "marketing": "تسويق",
            "operations": "عمليات",
            "academic": "أكاديميا",
        },
        "priority_actions": ["إجراء عاجل"],
    }
    insights.update(overrides)
    return insights


def test_template_escapes_dynamic_html_values():
    payload = "<script>alert('xss')</script>"
    insights = _insights(
        executive_summary=payload,
        future_predictions="<img src=x onerror=alert(1)>",
        department_insights={
            "c_level": "<b>c</b>",
            "sales": "<i>s</i>",
            "marketing": "<u>m</u>",
            "operations": "<p>o</p>",
            "academic": "<a href='#'>a</a>",
        },
        priority_actions=[payload, "إجراء عاجل"],
    )

    rendered = email_reporter.build_html_template(METRICS, insights)

    assert "<script>alert" not in rendered
    assert "&lt;script&gt;alert(&#x27;xss&#x27;)&lt;/script&gt;" in rendered
    assert "<img src=x" not in rendered
    assert "&lt;img src=x onerror=alert(1)&gt;" in rendered
    assert "&lt;b&gt;c&lt;/b&gt;" in rendered
    assert "&lt;i&gt;s&lt;/i&gt;" in rendered
    assert "&lt;u&gt;m&lt;/u&gt;" in rendered
    assert "&lt;p&gt;o&lt;/p&gt;" in rendered
    assert "&lt;a href=&#x27;#&#x27;&gt;a&lt;/a&gt;" in rendered
    assert "إجراء عاجل" in rendered


def test_template_renders_metrics_and_chart_links():
    rendered = email_reporter.build_html_template(METRICS, _insights())

    assert "1,000" in rendered
    assert "12,000" in rendered
    assert "https://quickchart.io/chart?c=" in rendered
    assert "ملخص تنفيذي" in rendered


def test_chart_url_encodes_configuration():
    url = email_reporter.generate_chart_url({"type": "bar", "data": {"labels": ["a"]}})
    assert url.startswith("https://quickchart.io/chart?c=")
    assert "&w=500&h=240&bkg=%230B1120" in url
