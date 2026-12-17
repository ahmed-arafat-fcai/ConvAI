"""analytics/metrics_engine.py - Multi-Horizon Quantitative & Qualitative BI Engine."""
from __future__ import annotations

import os
from datetime import datetime, timedelta
from typing import Any, Dict
import psycopg
from dotenv import load_dotenv

load_dotenv()
POSTGRES_DB_URL = os.getenv("POSTGRES_DB_URL", "")


async def fetch_executive_metrics() -> Dict[str, Any]:
    """استخراج تقرير المقاييس بثلاث نوافذ زمنية (يومي، أسبوعي، شهري) مع الصوت الميداني."""
    if not POSTGRES_DB_URL:
        return {}

    now = datetime.utcnow()
    day_1 = now - timedelta(days=1)
    day_2 = now - timedelta(days=2)
    week_1 = now - timedelta(days=7)
    week_2 = now - timedelta(days=14)
    month_1 = now - timedelta(days=30)
    month_2 = now - timedelta(days=60)

    async with await psycopg.AsyncConnection.connect(POSTGRES_DB_URL, autocommit=True) as conn:
        async with conn.cursor() as cur:

            # 1. تحليل الإيرادات عبر الفترات الثلاث
            # يومي
            await cur.execute("""
                SELECT 
                    COALESCE(SUM(CASE WHEN created_at >= %s THEN amount ELSE 0 END), 0),
                    COALESCE(SUM(CASE WHEN created_at >= %s AND created_at < %s THEN amount ELSE 0 END), 0)
                FROM receipt_transactions WHERE status = 'verified';
            """, (day_1, day_2, day_1))
            rev_day_cur, rev_day_prev = await cur.fetchone()

            # أسبوعي
            await cur.execute("""
                SELECT 
                    COALESCE(SUM(CASE WHEN created_at >= %s THEN amount ELSE 0 END), 0),
                    COALESCE(SUM(CASE WHEN created_at >= %s AND created_at < %s THEN amount ELSE 0 END), 0)
                FROM receipt_transactions WHERE status = 'verified';
            """, (week_1, week_2, week_1))
            rev_week_cur, rev_week_prev = await cur.fetchone()

            # شهري
            await cur.execute("""
                SELECT 
                    COALESCE(SUM(CASE WHEN created_at >= %s THEN amount ELSE 0 END), 0),
                    COALESCE(SUM(CASE WHEN created_at >= %s AND created_at < %s THEN amount ELSE 0 END), 0)
                FROM receipt_transactions WHERE status = 'verified';
            """, (month_1, month_2, month_1))
            rev_month_cur, rev_month_prev = await cur.fetchone()

            # 2. قمع الحجوزات ونسب التحويل
            await cur.execute("""
                SELECT 
                    COUNT(CASE WHEN created_at >= %s THEN 1 END) AS d_book,
                    COUNT(CASE WHEN created_at >= %s THEN 1 END) AS w_book,
                    COUNT(CASE WHEN created_at >= %s THEN 1 END) AS m_book
                FROM bookings;
            """, (day_1, week_1, month_1))
            d_book, w_book, m_book = await cur.fetchone()

            await cur.execute("""
                SELECT 
                    COUNT(CASE WHEN created_at >= %s THEN 1 END) AS d_tx,
                    COUNT(CASE WHEN created_at >= %s THEN 1 END) AS w_tx,
                    COUNT(CASE WHEN created_at >= %s THEN 1 END) AS m_tx
                FROM receipt_transactions WHERE status = 'verified';
            """, (day_1, week_1, month_1))
            d_tx, w_tx, m_tx = await cur.fetchone()

            # 3. اتجاهات الطلب على اللغات وتوزيع الـ CEFR (للرسم البياني)
            await cur.execute("""
                SELECT target_language, COUNT(*) AS count
                FROM bookings WHERE created_at >= %s
                GROUP BY target_language ORDER BY count DESC;
            """, (month_1,))
            languages_distribution = dict(await cur.fetchall())

            await cur.execute("""
                SELECT assessed_level, COUNT(*) 
                FROM placement_evaluations WHERE created_at >= %s
                GROUP BY assessed_level ORDER BY assessed_level;
            """, (month_1,))
            cefr_distribution = dict(await cur.fetchall())

            # 4. الصوت الميداني والاعتراضات ونقاط الضعف الصوتية
            await cur.execute("""
                SELECT objection_text, frequency 
                FROM pending_objections ORDER BY frequency DESC LIMIT 3;
            """)
            top_objections = [{"text": r[0], "frequency": r[1]} for r in await cur.fetchall()]

            await cur.execute("""
                SELECT assessed_level, areas_for_growth 
                FROM placement_evaluations WHERE areas_for_growth IS NOT NULL 
                ORDER BY created_at DESC LIMIT 4;
            """)
            voice_weaknesses = [{"level": r[0], "weakness": r[1]} for r in await cur.fetchall()]

            growth_val = 0.0
            if float(rev_week_prev) > 0:
                growth_val = round(
                    ((float(rev_week_cur) - float(rev_week_prev)) / float(rev_week_prev) * 100),
                    1,
                )

            return {
                "daily": {
                    "revenue": float(rev_day_cur),
                    "bookings": d_book,
                    "deposits_verified": d_tx,
                    "conversion_rate": round((d_tx / d_book * 100), 1) if d_book > 0 else 0.0,
                },
                "weekly": {
                    "revenue": float(rev_week_cur),
                    "prev_revenue": float(rev_week_prev),
                    "growth": growth_val,
                    "bookings": int(w_book),
                    "deposits_verified": int(w_tx),
                    "conversion_rate": round((w_tx / w_book * 100), 1) if w_book > 0 else 0.0,
                },
                "monthly": {
                    "revenue": float(rev_month_cur),
                    "bookings": m_book,
                    "deposits_verified": m_tx,
                    "conversion_rate": round((m_tx / m_book * 100), 1) if m_book > 0 else 0.0,
                },
                "charts_data": {
                    "languages": languages_distribution,
                    "cefr": cefr_distribution,
                },
                "qualitative_pulse": {
                    "objections": top_objections,
                    "voice_weaknesses": voice_weaknesses,
                },
            }