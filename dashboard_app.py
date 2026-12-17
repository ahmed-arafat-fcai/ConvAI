"""dashboard_app.py - Production-Ready Executive BI Dashboard with Full RTL & Robust Async Handling."""
from __future__ import annotations

import asyncio
import html
import json
import os
from datetime import datetime, timedelta

import pandas as pd
import plotly.express as px
import psycopg
import streamlit as st
from dotenv import load_dotenv

load_dotenv()
POSTGRES_DB_URL = os.getenv("POSTGRES_DB_URL", "")

st.set_page_config(
    page_title="ConvAI | لوحة القيادة التنفيذية",
    page_icon="📊",
    layout="wide",
    initial_sidebar_state="expanded"
)

# تخصيص ثيم داكن وفاخر مع دعم كامل للغة العربية (RTL)
st.markdown("""
<style>
    /* فرض الاتجاه العربي وتنسيق الخطوط */
    html, body, [class*="css"] {
        direction: rtl;
        text-align: right;
        font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, Helvetica, Arial, sans-serif;
    }
    
    .stApp {
        background-color: #070B14;
    }

    /* كروت المؤشرات العلوية */
    div[data-testid="stMetric"] {
        background-color: #111827 !important;
        border: 1px solid #1F2937 !important;
        border-radius: 12px !important;
        padding: 16px 20px !important;
        box-shadow: 0 4px 12px rgba(0, 0, 0, 0.4);
    }
    div[data-testid="stMetricLabel"] {
        font-size: 13px !important;
        color: #9CA3AF !important;
        font-weight: 600;
        text-align: right;
    }
    div[data-testid="stMetricValue"] {
        font-size: 26px !important;
        font-weight: 800 !important;
        color: #F8FAFC !important;
        text-align: right;
    }
    div[data-testid="stMetricDelta"] {
        text-align: right;
        direction: ltr;
        font-weight: 700;
    }

    /* التبويبات العلوية */
    button[data-baseweb="tab"] {
        font-size: 14px !important;
        font-weight: 700 !important;
        padding: 10px 18px !important;
        color: #94A3B8 !important;
    }
    button[data-baseweb="tab"][aria-selected="true"] {
        color: #F59E0B !important;
        border-bottom-color: #F59E0B !important;
    }

    /* الشريط الجانبي */
    section[data-testid="stSidebar"] {
        background-color: #0B1120;
        border-left: 1px solid #1F2937;
    }

    /* كروت المحتوى المخصصة */
    .custom-card {
        background-color: #111827;
        border: 1px solid #1F2937;
        border-radius: 12px;
        padding: 18px 20px;
        margin-bottom: 14px;
    }
</style>
""", unsafe_allow_html=True)


# ----------------- جلب البيانات الحية -----------------
@st.cache_data(ttl=30)
def fetch_database_records():
    if not POSTGRES_DB_URL:
        return pd.DataFrame(), pd.DataFrame(), pd.DataFrame(), pd.DataFrame(), pd.DataFrame()

    with psycopg.connect(POSTGRES_DB_URL) as conn:
        df_b = pd.read_sql("SELECT * FROM bookings ORDER BY created_at DESC;", conn)
        df_r = pd.read_sql("SELECT * FROM receipt_transactions ORDER BY created_at DESC;", conn)
        df_p = pd.read_sql("SELECT * FROM placement_evaluations ORDER BY created_at DESC;", conn)
        df_f = pd.read_sql("SELECT * FROM follow_up_queue ORDER BY created_at DESC;", conn)
        try:
            df_o = pd.read_sql("SELECT * FROM pending_objections ORDER BY created_at DESC;", conn)
        except Exception:
            df_o = pd.DataFrame()

    for df in [df_b, df_r, df_p, df_f, df_o]:
        if not df.empty and "created_at" in df.columns:
            df["created_at"] = pd.to_datetime(df["created_at"])

    if not df_r.empty and "amount" in df_r.columns:
        df_r["amount"] = pd.to_numeric(df_r["amount"], errors="coerce").fillna(0.0)

    return df_b, df_r, df_p, df_f, df_o


df_bookings, df_receipts, df_placement, df_followup, df_objections = fetch_database_records()

# ----------------- الشريط الجانبي والفلاتر -----------------
st.sidebar.markdown("### ⚡ تحكم المنظومة")
st.sidebar.caption("لوحة ذكاء الأعمال المباشرة • اتصال حي بقاعدة البيانات")

horizon = st.sidebar.radio(
    "المدى الزمني للمقارنات:",
    ["اليومي (آخر 24 ساعة)", "الأسبوعي (آخر 7 أيام)", "الشهري (آخر 30 يوماً)", "جميع البيانات المسجلة"],
    index=1
)

all_languages = ["الكل"]
if not df_bookings.empty and "target_language" in df_bookings.columns:
    all_languages += [l for l in df_bookings["target_language"].dropna().unique() if str(l).strip()]

selected_language = st.sidebar.selectbox("تصفية حسب اللغة:", all_languages)

# حساب حدود الفترات الزمنية
now = datetime.utcnow()
if horizon == "اليومي (آخر 24 ساعة)":
    start_cur = now - timedelta(days=1)
    start_prev = now - timedelta(days=2)
elif horizon == "الأسبوعي (آخر 7 أيام)":
    start_cur = now - timedelta(days=7)
    start_prev = now - timedelta(days=14)
elif horizon == "الشهري (آخر 30 يوماً)":
    start_cur = now - timedelta(days=30)
    start_prev = now - timedelta(days=60)
else:
    start_cur = datetime(2020, 1, 1)
    start_prev = None

# التصفية التفاعلية
f_book = df_bookings[df_bookings["created_at"] >= start_cur] if not df_bookings.empty else pd.DataFrame()
f_rec = df_receipts[df_receipts["created_at"] >= start_cur] if not df_receipts.empty else pd.DataFrame()
f_plm = df_placement[df_placement["created_at"] >= start_cur] if not df_placement.empty else pd.DataFrame()
f_flw = df_followup[df_followup["created_at"] >= start_cur] if not df_followup.empty else pd.DataFrame()

if selected_language != "الكل":
    if not f_book.empty and "target_language" in f_book.columns:
        f_book = f_book[f_book["target_language"] == selected_language]
    if not f_plm.empty and "target_language" in f_plm.columns:
        f_plm = f_plm[f_plm["target_language"] == selected_language]

# حساب نسب النمو والمؤشرات
prev_rev = 0.0
prev_book = 0
if start_prev is not None:
    p_rec = df_receipts[(df_receipts["created_at"] >= start_prev) & (df_receipts["created_at"] < start_cur)]
    p_book = df_bookings[(df_bookings["created_at"] >= start_prev) & (df_bookings["created_at"] < start_cur)]
    prev_rev = p_rec[p_rec["status"] == "verified"]["amount"].sum() if not p_rec.empty else 0.0
    prev_book = len(p_book)

cur_rev = f_rec[f_rec["status"] == "verified"]["amount"].sum() if not f_rec.empty else 0.0
cur_book = len(f_book)
verified_tx = len(f_rec[f_rec["status"] == "verified"]) if not f_rec.empty else 0
conv_rate = round((verified_tx / cur_book * 100), 1) if cur_book > 0 else 0.0

rev_delta = f"{round(((cur_rev - prev_rev) / prev_rev * 100), 1)}%" if prev_rev > 0 else None
book_delta = f"{round(((cur_book - prev_book) / prev_book * 100), 1)}%" if prev_book > 0 else None

# ----------------- الهيدر وبطاقات الأداء -----------------
st.title("📊 لوحة القيادة التنفيذية ومؤشرات الأداء الشاملة")
st.markdown(f"**نطاق العرض:** {horizon} &nbsp;|&nbsp; **اللغة:** {selected_language}")
st.write("")

c1, c2, c3, c4 = st.columns(4)
with c1:
    st.metric("💰 المحصل المالي المعتمد", f"{cur_rev:,.0f} ج.م", delta=rev_delta)
with c2:
    st.metric("🏷️ إجمالي الحجوزات المسجلة", f"{cur_book} حجز", delta=book_delta)
with c3:
    st.metric("💳 إيصالات الديبوزيت المؤكدة", f"{verified_tx} إيصال")
with c4:
    st.metric("🎯 نسبة تحويل الحجز لدفع", f"{conv_rate}%")

st.write("")
st.divider()

# ----------------- التبويبات الرئيسية -----------------
tab1, tab2, tab3, tab4, tab5 = st.tabs([
    "📈 الأداء المالي والتسويقي",
    "💼 قمع المبيعات والحجوزات",
    "🎓 التقييم اللغوي (CEFR)",
    "⚙️ العمليات والاعتراضات",
    "🧠 مستشار الذكاء الاصطناعي (Gemini)"
])

# 1. المالي والتسويق
with tab1:
    col_t1_1, col_t1_2 = st.columns([1.2, 1])
    with col_t1_1:
        st.markdown("#### 📈 مسار الإيرادات المحصلة عبر الوقت")
        if not f_rec.empty:
            df_chart = f_rec.set_index("created_at").resample("D")["amount"].sum().reset_index()
            fig_rev = px.area(
                df_chart, x="created_at", y="amount",
                labels={"created_at": "التاريخ", "amount": "الإيراد (ج.م)"},
                color_discrete_sequence=["#38BDF8"]
            )
            fig_rev.update_layout(
                template="plotly_dark",
                paper_bgcolor="#070B14",
                plot_bgcolor="#111827",
                margin=dict(l=20, r=20, t=30, b=20)
            )
            st.plotly_chart(fig_rev, use_container_width=True)
        else:
            st.info("لا توجد حركات إيرادات مسجلة في هذا النطاق.")

    with col_t1_2:
        st.markdown("#### 🌐 توزيع الطلب على اللغات")
        if not f_book.empty and "target_language" in f_book.columns:
            lang_df = f_book["target_language"].value_counts().reset_index()
            lang_df.columns = ["اللغة", "الحجوزات"]
            fig_pie = px.pie(
                lang_df, values="الحجوزات", names="اللغة", hole=0.45,
                color_discrete_sequence=["#38BDF8", "#F59E0B", "#10B981", "#EC4899", "#8B5CF6"]
            )
            fig_pie.update_layout(
                template="plotly_dark",
                paper_bgcolor="#070B14",
                margin=dict(l=20, r=20, t=30, b=20)
            )
            st.plotly_chart(fig_pie, use_container_width=True)
        else:
            st.info("لا توجد بيانات حجوزات كافية.")

# 2. المبيعات وقمع التحويل
with tab2:
    col_t2_1, col_t2_2 = st.columns([1, 1.3])
    with col_t2_1:
        st.markdown("#### 📊 مراحل قمع الحجز (Funnel Stages)")
        if not f_book.empty and "status" in f_book.columns:
            st_df = f_book["status"].value_counts().reset_index()
            st_df.columns = ["الحالة", "العدد"]
            status_map = {"confirmed": "مؤكد", "pending": "معلق", "cancelled": "ملغي"}
            st_df["الحالة_المعربة"] = st_df["الحالة"].map(lambda x: status_map.get(x, x))
            
            fig_funnel = px.bar(
                st_df, x="الحالة_المعربة", y="العدد", color="الحالة_المعربة",
                text_auto=True,
                color_discrete_map={"مؤكد": "#10B981", "معلق": "#38BDF8", "ملغي": "#F87171"}
            )
            fig_funnel.update_layout(
                template="plotly_dark",
                paper_bgcolor="#070B14",
                plot_bgcolor="#111827",
                xaxis_title="حالة الحجز",
                yaxis_title="عدد الطلاب",
                showlegend=False
            )
            st.plotly_chart(fig_funnel, use_container_width=True)
        else:
            st.info("لا توجد حجوزات لعرض القمع.")

    with col_t2_2:
        st.markdown("#### 📋 سجل الحجوزات المباشر")
        if not f_book.empty:
            cols = [c for c in ["booking_id", "customer_name", "target_language", "status", "created_at"] if c in f_book.columns]
            st.dataframe(f_book[cols], use_container_width=True, height=290)
        else:
            st.info("لا توجد سجلات في هذا النطاق.")

# 3. الأكاديميا وتحديد المستوى
with tab3:
    col_t3_1, col_t3_2 = st.columns([1, 1])
    with col_t3_1:
        st.markdown("#### 🎓 توزيع مستويات الطلاب (CEFR Distribution)")
        if not f_plm.empty and "assessed_level" in f_plm.columns:
            cefr_df = f_plm["assessed_level"].value_counts().reset_index()
            cefr_df.columns = ["المستوى", "العدد"]
            fig_cefr = px.bar(cefr_df, x="المستوى", y="العدد", color="المستوى", text_auto=True)
            fig_cefr.update_layout(
                template="plotly_dark",
                paper_bgcolor="#070B14",
                plot_bgcolor="#111827",
                showlegend=False
            )
            st.plotly_chart(fig_cefr, use_container_width=True)
        else:
            st.info("لا توجد تقييمات صوتية في هذا النطاق.")

    with col_t3_2:
        st.markdown("#### 🎙️ أبرز نقاط الضعف الصوتية المستخرجة")
        if not f_plm.empty and "areas_for_growth" in f_plm.columns:
            valid_notes = f_plm.dropna(subset=["areas_for_growth"])
            if not valid_notes.empty:
                for _, r in valid_notes.head(5).iterrows():
                    st.markdown(f"""
                    <div style="background-color: #111827; border: 1px solid #1F2937; border-right: 4px solid #F59E0B; padding: 12px 16px; border-radius: 8px; margin-bottom: 8px;">
                        <span style="color: #38BDF8; font-weight: bold;">{html.escape(str(r.get('assessed_level', 'CEFR')))} - {html.escape(str(r.get('target_language', '')))}:</span>
                        <div style="color: #D1D5DB; font-size: 13px; margin-top: 4px;">{html.escape(str(r.get('areas_for_growth', '')))}</div>
                    </div>
                    """, unsafe_allow_html=True)
            else:
                st.info("لا توجد ملاحظات مسجلة.")
        else:
            st.info("لا توجد بيانات تقييم صوتي.")

# 4. العمليات والاعتراضات
with tab4:
    col_t4_1, col_t4_2 = st.columns([1.1, 1])
    with col_t4_1:
        st.markdown("#### 💬 بنك اعتراضات الطلاب الأكثر تكراراً")
        if not df_objections.empty:
            obj_col = "objection_text" if "objection_text" in df_objections.columns else "customer_query"
            
            # فلترة القيم الفارغة والتأكد من وجود نصوص صالحة
            valid_objs = df_objections[df_objections[obj_col].notna() & (df_objections[obj_col].astype(str).str.strip() != "nan")]
            
            if not valid_objs.empty:
                for _, r in valid_objs.head(5).iterrows():
                    st.markdown(f"""
                    <div style="background-color: #111827; border: 1px solid #1F2937; padding: 14px; border-radius: 10px; margin-bottom: 10px;">
                        <div style="color: #F87171; font-weight: bold; font-size: 13px;">🔴 الاعتراض: {html.escape(str(r.get(obj_col, '')))}</div>
                        <div style="color: #34D399; font-size: 12.5px; margin-top: 6px;">🟢 الرد المعتمد: {html.escape(str(r.get('proposed_answer', 'لا يوجد رد معتمد مسجل')))}</div>
                    </div>
                    """, unsafe_allow_html=True)
            else:
                st.info("لا توجد نصوص اعتراضات مسجلة بعد.")
        else:
            st.info("جدول الاعتراضات فارغ.")

    with col_t4_2:
        st.markdown("#### 🔄 نشاط حملات المتابعة التلقائية")
        if not f_flw.empty and "campaign_type" in f_flw.columns:
            camp_df = f_flw["campaign_type"].value_counts().reset_index()
            camp_df.columns = ["نوع الحملة", "الرسائل"]
            fig_camp = px.bar(camp_df, x="نوع الحملة", y="رسائل", color="نوع الحملة", text_auto=True)
            fig_camp.update_layout(
                template="plotly_dark",
                paper_bgcolor="#070B14",
                plot_bgcolor="#111827",
                showlegend=False
            )
            st.plotly_chart(fig_camp, use_container_width=True)
        else:
            st.info("لا توجد رسائل متابعة مسجلة في هذا النطاق.")

# 5. مستشار الذكاء الاصطناعي الفوري
with tab5:
    st.markdown("#### 🧠 المستشار الاستراتيجي الفوري للأكاديمية")
    st.caption("توليد تقييم تنفيذي لحظي يربط بين حركة التدفق المالي واعتراضات العملاء الميدانية عبر Gemini 3.")

    if st.button("🚀 توليد استشارة استراتيجية للمؤشرات الحالية", use_container_width=False):
        with st.spinner("⏳ جاري تحليل المؤشرات وصياغة التوجيهات الاستراتيجية..."):
            try:
                from analytics.metrics_engine import fetch_executive_metrics
                from analytics.analytics_agent import generate_executive_insights

                # تشغيل آمن للـ Async داخل بيئة Streamlit المتزامنة
                def run_async_task(coro):
                    try:
                        loop = asyncio.get_event_loop()
                    except RuntimeError:
                        loop = asyncio.new_event_loop()
                        asyncio.set_event_loop(loop)
                    
                    if loop.is_running():
                        import nest_asyncio
                        nest_asyncio.apply()
                        return loop.run_until_complete(coro)
                    else:
                        return loop.run_until_complete(coro)

                metrics_data = run_async_task(fetch_executive_metrics())
                insights = run_async_task(generate_executive_insights(metrics_data))

                st.success("تم إتمام التحليل الاستراتيجي بنجاح!")

                # عرض الملخص
                st.markdown(f"""
                <div style="background-color: #111827; border: 1px solid #1F2937; padding: 18px 22px; border-radius: 12px; margin-bottom: 16px;">
                    <div style="font-size: 15px; font-weight: 800; color: #38BDF8; margin-bottom: 8px;">💡 نبض الأعمال والتحليل العام</div>
                    <p style="color: #D1D5DB; font-size: 13.5px; line-height: 1.7; margin: 0 0 12px 0;">{html.escape(str(insights.get('executive_summary', '')))}</p>
                    <div style="background-color: #161F33; border-radius: 8px; padding: 10px 14px; font-size: 13px; color: #93C5FD; border-right: 4px solid #38BDF8;">
                        🔮 <strong>توقع الأسبوع القادم:</strong> {html.escape(str(insights.get('future_predictions', '')))}
                    </div>
                </div>
                """, unsafe_allow_html=True)

                # توجيهات الأقسام
                st.markdown("##### 🎯 توجيهات الأقسام التنفيذية:")
                dept = insights.get("department_insights", {})
                d_col1, d_col2 = st.columns(2)

                with d_col1:
                    st.info(f"💼 **المبيعات:** {dept.get('sales', '')}")
                    st.warning(f"📣 **التسويق:** {dept.get('marketing', '')}")

                with d_col2:
                    st.success(f"⚙️ **العمليات:** {dept.get('operations', '')}")
                    st.error(f"🎓 **الأكاديميا:** {dept.get('academic', '')}")

            except Exception as e:
                st.error(f"حدث خطأ أثناء الاتصال بالذكاء الاصطناعي: {e}")