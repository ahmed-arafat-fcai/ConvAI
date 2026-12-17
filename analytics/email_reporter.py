"""analytics/email_reporter.py - Full-fledged Executive Email with Dynamic Charts & Multi-Period KPIs."""
from __future__ import annotations

import html
import json
import os
import smtplib
import urllib.parse
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText
from dotenv import load_dotenv

from analytics.metrics_engine import fetch_executive_metrics
from analytics.analytics_agent import generate_executive_insights

load_dotenv()

SMTP_SERVER = os.getenv("SMTP_SERVER", "smtp.gmail.com")
SMTP_PORT = int(os.getenv("SMTP_PORT", "587"))
SMTP_USER = os.getenv("SMTP_USER", "")
SMTP_PASSWORD = os.getenv("SMTP_PASSWORD", "")
EXECUTIVE_EMAIL_RECIPIENT = os.getenv("EXECUTIVE_EMAIL_RECIPIENT", "")


def generate_chart_url(chart_config: dict) -> str:
    """توليد رابط صورة رسم بياني آمن ومتوافق مع Gmail."""
    json_str = json.dumps(chart_config)
    encoded = urllib.parse.quote(json_str)
    return f"https://quickchart.io/chart?c={encoded}&w=500&h=240&bkg=%230B1120"


def build_html_template(metrics: dict, insights: dict) -> str:
    daily = metrics.get("daily", {})
    weekly = metrics.get("weekly", {})
    monthly = metrics.get("monthly", {})
    charts = metrics.get("charts_data", {})
    dept = insights.get("department_insights", {})
    actions = insights.get("priority_actions", [])
    esc = html.escape

    # توليد رسم بياني لتوزيع اللغات
    lang_data = charts.get("languages", {})
    lang_chart_config = {
        "type": "doughnut",
        "data": {
            "labels": list(lang_data.keys()),
            "datasets": [{"data": list(lang_data.values()), "backgroundColor": ["#38BDF8", "#F59E0B", "#10B981", "#EC4899", "#8B5CF6"]}]
        },
        "options": {
            "legend": {"labels": {"fontColor": "#E2E8F0", "fontSize": 11}},
            "plugins": {"datalabels": {"display": False}}
        }
    }
    lang_chart_url = generate_chart_url(lang_chart_config)

    # توليد رسم بياني لتوزيع مستويات CEFR الصوتية
    cefr_data = charts.get("cefr", {})
    cefr_chart_config = {
        "type": "bar",
        "data": {
            "labels": list(cefr_data.keys()),
            "datasets": [{"label": "عدد الطلاب", "data": list(cefr_data.values()), "backgroundColor": "#38BDF8"}]
        },
        "options": {
            "legend": {"display": False},
            "scales": {
                "yAxes": [{"ticks": {"fontColor": "#94A3B8", "beginAtZero": True}}],
                "xAxes": [{"ticks": {"fontColor": "#E2E8F0"}}]
            }
        }
    }
    cefr_chart_url = generate_chart_url(cefr_chart_config)

    actions_html = "".join([
        f"""<li style="margin-bottom: 10px; color: #F1F5F9; font-size: 13.5px; line-height: 1.6;">
            <strong style="color: #F59E0B; margin-left: 6px;">✔</strong> {esc(str(act))}
        </li>""" for act in actions
    ])

    return f"""<!DOCTYPE html>
<html lang="ar" dir="rtl">
<head>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0">
    <title>Executive Strategic Briefing</title>
</head>
<body style="margin: 0; padding: 24px 10px; background-color: #070B14; font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, sans-serif; direction: rtl; text-align: right; color: #E2E8F0;">

    <table align="center" border="0" cellpadding="0" cellspacing="0" width="100%" style="max-width: 680px; background-color: #111827; border-radius: 16px; border: 1px solid #1F2937; overflow: hidden; box-shadow: 0 12px 30px rgba(0,0,0,0.6);">
        
        <!-- الهيدر -->
        <tr>
            <td style="padding: 28px 32px; background: linear-gradient(135deg, #1F2937 0%, #111827 100%); border-bottom: 1px solid #374151;">
                <h1 style="margin: 0; font-size: 22px; color: #F59E0B; font-weight: 800;">
                    📊 التقرير التنفيذي الشامل (Daily, Weekly & Monthly Pulse)
                </h1>
                <p style="margin: 8px 0 0 0; font-size: 13px; color: #9CA3AF;">
                    جزء مقتضب من لوحة التحكم التفاعلية الكبرى للأكاديمية • مدعوم بـ Gemini 3
                </p>
            </td>
        </tr>

        <!-- جدول المقارنات الزمنية (يومي / أسبوعي / شهري) -->
        <tr>
            <td style="padding: 24px 32px 12px 32px;">
                <div style="font-size: 14px; font-weight: 700; color: #38BDF8; margin-bottom: 12px;">
                    ⏱️ مقارنة المقاييس عبر الفترات الزمنية
                </div>
                <table width="100%" border="0" cellpadding="8" cellspacing="0" style="background-color: #0B1120; border-radius: 10px; border: 1px solid #1F2937; text-align: center; font-size: 12.5px;">
                    <tr style="border-bottom: 1px solid #1F2937; color: #9CA3AF;">
                        <th style="padding: 10px; text-align: right;">الفترة</th>
                        <th>المحصل (ج.م)</th>
                        <th>الحجوزات</th>
                        <th>الديبوزيت</th>
                        <th>نسبة التحويل</th>
                    </tr>
                    <tr style="border-bottom: 1px solid #161F33; color: #F8FAFC;">
                        <td style="padding: 10px; text-align: right; font-weight: bold; color: #FBBF24;">آخر 24 ساعة</td>
                        <td style="direction: ltr;">{daily.get('revenue', 0):,.0f}</td>
                        <td>{daily.get('bookings', 0)}</td>
                        <td>{daily.get('deposits_verified', 0)}</td>
                        <td style="color: #34D399; font-weight: bold;">{daily.get('conversion_rate', 0)}%</td>
                    </tr>
                    <tr style="border-bottom: 1px solid #161F33; color: #F8FAFC;">
                        <td style="padding: 10px; text-align: right; font-weight: bold; color: #38BDF8;">آخر 7 أيام</td>
                        <td style="direction: ltr;">{weekly.get('revenue', 0):,.0f}</td>
                        <td>{weekly.get('bookings', 0)}</td>
                        <td>{weekly.get('deposits_verified', 0)}</td>
                        <td style="color: #34D399; font-weight: bold;">{weekly.get('conversion_rate', 0)}%</td>
                    </tr>
                    <tr style="color: #F8FAFC;">
                        <td style="padding: 10px; text-align: right; font-weight: bold; color: #A78BFA;">آخر 30 يوماً</td>
                        <td style="direction: ltr;">{monthly.get('revenue', 0):,.0f}</td>
                        <td>{monthly.get('bookings', 0)}</td>
                        <td>{monthly.get('deposits_verified', 0)}</td>
                        <td style="color: #34D399; font-weight: bold;">{monthly.get('conversion_rate', 0)}%</td>
                    </tr>
                </table>
            </td>
        </tr>

        <!-- الرسوم البيانية التفاعلية المدمجة -->
        <tr>
            <td style="padding: 12px 32px;">
                <table width="100%" border="0" cellpadding="0" cellspacing="0">
                    <tr>
                        <td width="48%" style="background-color: #0B1120; border: 1px solid #1F2937; border-radius: 12px; padding: 14px; text-align: center;">
                            <div style="font-size: 13px; font-weight: 700; color: #E2E8F0; margin-bottom: 8px;">توزيع الطلب على اللغات</div>
                            <img src="{lang_chart_url}" alt="Languages Distribution" style="width: 100%; max-width: 250px; height: auto; border-radius: 6px;">
                        </td>
                        <td width="4%"></td>
                        <td width="48%" style="background-color: #0B1120; border: 1px solid #1F2937; border-radius: 12px; padding: 14px; text-align: center;">
                            <div style="font-size: 13px; font-weight: 700; color: #E2E8F0; margin-bottom: 8px;">مستويات الطلاب الصوتية (CEFR)</div>
                            <img src="{cefr_chart_url}" alt="CEFR Levels" style="width: 100%; max-width: 250px; height: auto; border-radius: 6px;">
                        </td>
                    </tr>
                </table>
            </td>
        </tr>

        <!-- الملخص التنفيذي وتوقعات الأعمال -->
        <tr>
            <td style="padding: 12px 32px;">
                <div style="background-color: #0B1120; border: 1px solid #1F2937; border-radius: 12px; padding: 20px;">
                    <div style="font-size: 15px; font-weight: 800; color: #38BDF8; margin-bottom: 8px;">
                        💡 الرؤية الاستراتيجية وتوقعات الذكاء الاصطناعي
                    </div>
                    <p style="margin: 0 0 14px 0; font-size: 13.5px; color: #D1D5DB; line-height: 1.7;">
                        {esc(str(insights.get('executive_summary', '')))}
                    </p>
                    <div style="background-color: #161F33; border-radius: 8px; padding: 12px; font-size: 13px; color: #93C5FD; border-right: 4px solid #38BDF8; line-height: 1.5;">
                        🔮 <strong>توقع الذكاء الاصطناعي:</strong> {esc(str(insights.get('future_predictions', '')))}
                    </div>
                </div>
            </td>
        </tr>

        <!-- تحليلات وتوجيهات الأقسام -->
        <tr>
            <td style="padding: 12px 32px;">
                <div style="background-color: #0B1120; border: 1px solid #1F2937; border-radius: 12px; padding: 20px;">
                    <div style="font-size: 15px; font-weight: 800; color: #F59E0B; margin-bottom: 14px;">
                        🎯 تحليلات وتوجيهات الأقسام
                    </div>

                    <div style="margin-bottom: 12px; padding-bottom: 10px; border-bottom: 1px dashed #1F2937;">
                        <span style="font-weight: 800; color: #FBBF24; font-size: 13.5px;">🏛️ الإدارة العامة <bdi style="direction: ltr; color: #9CA3AF;">(C-Level):</bdi></span>
                        <div style="margin-top: 4px; font-size: 13px; color: #CBD5E1; line-height: 1.5;">{esc(str(dept.get('c_level', '')))}</div>
                    </div>

                    <div style="margin-bottom: 12px; padding-bottom: 10px; border-bottom: 1px dashed #1F2937;">
                        <span style="font-weight: 800; color: #FBBF24; font-size: 13.5px;">💼 المبيعات والتحويل <bdi style="direction: ltr; color: #9CA3AF;">(Sales):</bdi></span>
                        <div style="margin-top: 4px; font-size: 13px; color: #CBD5E1; line-height: 1.5;">{esc(str(dept.get('sales', '')))}</div>
                    </div>

                    <div style="margin-bottom: 12px; padding-bottom: 10px; border-bottom: 1px dashed #1F2937;">
                        <span style="font-weight: 800; color: #FBBF24; font-size: 13.5px;">📣 التسويق والحملات <bdi style="direction: ltr; color: #9CA3AF;">(Marketing):</bdi></span>
                        <div style="margin-top: 4px; font-size: 13px; color: #CBD5E1; line-height: 1.5;">{esc(str(dept.get('marketing', '')))}</div>
                    </div>

                    <div style="margin-bottom: 12px; padding-bottom: 10px; border-bottom: 1px dashed #1F2937;">
                        <span style="font-weight: 800; color: #FBBF24; font-size: 13.5px;">⚙️ العمليات والتحصيل <bdi style="direction: ltr; color: #9CA3AF;">(Operations):</bdi></span>
                        <div style="margin-top: 4px; font-size: 13px; color: #CBD5E1; line-height: 1.5;">{esc(str(dept.get('operations', '')))}</div>
                    </div>

                    <div>
                        <span style="font-weight: 800; color: #FBBF24; font-size: 13.5px;">🎓 الأكاديميا والمناهج <bdi style="direction: ltr; color: #9CA3AF;">(Instructors):</bdi></span>
                        <div style="margin-top: 4px; font-size: 13px; color: #CBD5E1; line-height: 1.5;">{esc(str(dept.get('academic', '')))}</div>
                    </div>
                </div>
            </td>
        </tr>

        <!-- الإجراءات العاجلة -->
        <tr>
            <td style="padding: 12px 32px 28px 32px;">
                <div style="background-color: #171E2E; border: 1px solid #D97706; border-radius: 12px; padding: 20px;">
                    <div style="font-size: 15px; font-weight: 800; color: #FBBF24; margin-bottom: 10px;">
                        ⚡ قرارات وإجراءات تنفيذية موصى بها
                    </div>
                    <ul style="margin: 0; padding-right: 20px; list-style-type: none;">
                        {actions_html}
                    </ul>
                </div>
            </td>
        </tr>

        <!-- الفوتر ورابط الداشبورد الكاملة -->
        <tr>
            <td style="padding: 20px 32px; background-color: #070B14; border-top: 1px solid #1F2937; text-align: center;">
                <div style="font-size: 12.5px; color: #94A3B8; margin-bottom: 6px;">
                    🔗 للوصول إلى لوحة التحكم الكاملة والتحليلات الحية والتفاعلية:
                </div>
                <a href="http://localhost:8501" style="display: inline-block; background-color: #2563EB; color: #FFFFFF; text-decoration: none; padding: 8px 18px; border-radius: 6px; font-size: 12px; font-weight: bold;">
                    فتح الداشبورد التفاعلية (Streamlit Live)
                </a>
            </td>
        </tr>

    </table>

</body>
</html>
"""


async def send_daily_executive_email():
    """المعالج النهائي لإرسال التقرير الغني والرسوم البيانية للإيميل."""
    print("⏳ جاري سحب مؤشرات الأداء المتعددة (يومي/أسبوعي/شهري) ونبض الاعتراضات...")
    metrics = await fetch_executive_metrics()

    print("🧠 جاري التحليل الاستراتيجي وربط المؤشرات عبر Gemini 3...")
    insights = await generate_executive_insights(metrics)

    html_content = build_html_template(metrics, insights)

    clean_user = SMTP_USER.strip() if SMTP_USER else ""
    clean_pwd = SMTP_PASSWORD.replace(" ", "").strip() if SMTP_PASSWORD else ""
    clean_recipient = EXECUTIVE_EMAIL_RECIPIENT.strip() if EXECUTIVE_EMAIL_RECIPIENT else ""

    if not clean_user or not clean_pwd or not clean_recipient:
        print("⚠️ إعدادات SMTP غير مكتملة، حفظ التقرير محلياً...")
        with open("executive_report_preview.html", "w", encoding="utf-8") as f:
            f.write(html_content)
        return

    msg = MIMEMultipart("alternative")
    msg["Subject"] = "📈 التقرير التنفيذي الشامل - مؤشرات الفترات والرسوم البيانية"
    msg["From"] = f"AI Academy Co-Pilot <{clean_user}>"
    msg["To"] = clean_recipient
    msg.attach(MIMEText(html_content, "html", "utf-8"))

    try:
        print(f"📧 جاري إرسال التقرير إلى {clean_recipient}...")
        with smtplib.SMTP(SMTP_SERVER, SMTP_PORT, timeout=20) as server:
            server.starttls()
            server.login(clean_user, clean_pwd)
            server.sendmail(clean_user, clean_recipient, msg.as_string())
        print("✅ تم إرسال التقرير التنفيذي الشامل المزود بالرسوم البيانية بنجاح تام!")
    except Exception as e:
        print(f"❌ خطأ أثناء إرسال البريد: {e}")