# =============================================================================
# MANUAL INTEGRATION SCRIPT - NOT FOR AUTOMATED TESTS OR CI
# Side effects: calls the paid Gemini API with a live network request.
# The function below is named `test_*`; pytest would collect and execute it if
# pointed at the repository root, so keep test discovery scoped to `tests/`.
# See docs/testing/test-strategy.md.
# =============================================================================
"""
test_campaign_agent.py
اختبار سريع لتوليد مقترح حملة تسويقية عبر AI Agent
"""
import json
from followup.campaign_agent import generate_campaign_proposal

def test_agent():
    print("⏳ جاري استدعاء الـ AI Agent لتوليد مقترح حملة...")
    proposal = generate_campaign_proposal(
        campaign_idea="عرض 20% بمناسبة بداية الفصل الدراسي الجديد على كورسات البرمجة واللغات",
        target_audience_hint="الطلاب والمهتمين الذين لم يستكملوا الحجز"
    )

    print("\n✅ تم استلام الرد من الـ Agent بنجاح:")
    print(json.dumps(proposal, ensure_ascii=False, indent=2))

if __name__ == "__main__":
    test_agent()