
import os
import json
from datetime import datetime, timedelta

from fastapi import FastAPI, Request, Header, HTTPException
from dotenv import load_dotenv

from linebot.v3 import WebhookHandler
from linebot.v3.exceptions import InvalidSignatureError

from linebot.v3.messaging import (
    Configuration,
    ApiClient,
    MessagingApi,
    ReplyMessageRequest,
    TextMessage
)

from linebot.v3.webhooks import (
    MessageEvent,
    TextMessageContent
)

from google import genai
from google.genai import types

from supabase import create_client, Client


# =========================================================
# LOAD ENVIRONMENT VARIABLES
# =========================================================

load_dotenv()

app = FastAPI(title="AOI - Personal Maid")

LINE_CHANNEL_ACCESS_TOKEN = os.environ.get("LINE_CHANNEL_ACCESS_TOKEN", "")
LINE_CHANNEL_SECRET = os.environ.get("LINE_CHANNEL_SECRET", "")
GEMINI_API_KEY = os.environ.get("GEMINI_API_KEY", "")
SUPABASE_URL = os.environ.get("SUPABASE_URL", "")
SUPABASE_KEY = os.environ.get("SUPABASE_KEY", "")


# =========================================================
# LINE SETUP
# =========================================================

line_config = Configuration(access_token=LINE_CHANNEL_ACCESS_TOKEN)
handler = WebhookHandler(LINE_CHANNEL_SECRET if LINE_CHANNEL_SECRET else "dummy_secret")


# =========================================================
# GEMINI SETUP
# =========================================================

ai_client = genai.Client(api_key=GEMINI_API_KEY) if GEMINI_API_KEY else None


# =========================================================
# SUPABASE SETUP
# =========================================================

supabase: Client = None

if SUPABASE_URL and SUPABASE_KEY:
    supabase = create_client(SUPABASE_URL, SUPABASE_KEY)


# =========================================================
# GEMINI MODEL
# =========================================================

MODEL_NAME = "gemini-3.5-flash-lite"


# =========================================================
# GET USER PROFILE
# =========================================================

def get_user_profile(user_id: str) -> dict:
    if not supabase:
        return {}

    try:
        response = (
            supabase
            .table("users")
            .select("age,gender,weight_kg,height_cm,medical_conditions")
            .eq("user_id", user_id)
            .execute()
        )

        if response.data:
            return response.data[0]

        return {}

    except Exception as e:
        print(f"Get user profile error: {e}")
        return {}


# =========================================================
# SAVE USER PROFILE
# =========================================================

def save_user_profile(user_id: str, profile_data: dict):
    if not supabase or not profile_data:
        return False

    update_payload = {"user_id": user_id}

    if profile_data.get("age") is not None:
        try:
            age = int(profile_data["age"])
            if 0 < age < 150:
                update_payload["age"] = age
        except (ValueError, TypeError):
            pass

    if profile_data.get("gender"):
        update_payload["gender"] = str(profile_data["gender"])[:20]

    if profile_data.get("weight_kg") is not None:
        try:
            weight = float(profile_data["weight_kg"])
            if 0 < weight < 500:
                update_payload["weight_kg"] = weight
        except (ValueError, TypeError):
            pass

    if profile_data.get("height_cm") is not None:
        try:
            height = float(profile_data["height_cm"])
            if 0 < height < 300:
                update_payload["height_cm"] = height
        except (ValueError, TypeError):
            pass

    if profile_data.get("medical_conditions"):
        update_payload["medical_conditions"] = str(
            profile_data["medical_conditions"]
        )[:500]

    if len(update_payload) > 1:
        try:
            supabase.table("users").upsert(
                update_payload,
                on_conflict="user_id"
            ).execute()

            print(f"Updated user profile for {user_id}")
            return True

        except Exception as e:
            print(f"Supabase update profile error: {e}")
            return False

    return False


# =========================================================
# CHECK TODAY LOG
# =========================================================

def check_today_log_exists(user_id: str) -> bool:
    if not supabase:
        return False

    today_start = datetime.now().replace(
        hour=0, minute=0, second=0, microsecond=0
    ).isoformat()

    try:
        response = (
            supabase
            .table("health_logs")
            .select("id")
            .eq("user_id", user_id)
            .gte("created_at", today_start)
            .execute()
        )

        return len(response.data) > 0

    except Exception as e:
        print(f"Check today log error: {e}")
        return False


# =========================================================
# CLEAN HEALTH DATA
# =========================================================

def clean_health_data(data: dict) -> dict:
    result = {
        "sleep_hours": None,
        "exercise_minutes": None,
        "stress_level": None,
        "mood": None,
        "water_ml": None,
        "notes": None
    }

    sleep = data.get("sleep_hours")
    if sleep is not None:
        try:
            sleep = float(sleep)
            if 0 <= sleep <= 24:
                result["sleep_hours"] = sleep
        except (ValueError, TypeError):
            pass

    exercise = data.get("exercise_minutes")
    if exercise is not None:
        try:
            exercise = int(exercise)
            if 0 <= exercise <= 1440:
                result["exercise_minutes"] = exercise
        except (ValueError, TypeError):
            pass

    stress = data.get("stress_level")
    if stress is not None:
        try:
            stress = int(stress)
            if 1 <= stress <= 10:
                result["stress_level"] = stress
        except (ValueError, TypeError):
            pass

    mood = data.get("mood")
    if mood:
        result["mood"] = str(mood)[:200]

    water = data.get("water_ml")
    if water is not None:
        try:
            water = int(water)
            if 0 <= water <= 20000:
                result["water_ml"] = water
        except (ValueError, TypeError):
            pass

    notes = data.get("notes")
    if notes:
        result["notes"] = str(notes)[:2000]

    return result


# =========================================================
# CHECK HEALTH DATA
# =========================================================

def contains_health_data(data: dict) -> bool:
    fields = [
        "sleep_hours",
        "exercise_minutes",
        "stress_level",
        "mood",
        "water_ml",
        "notes"
    ]

    return any(data.get(field) is not None for field in fields)


# =========================================================
# SAVE HEALTH LOG
# =========================================================

def save_health_log(user_id: str, data: dict):
    if not supabase:
        print("Supabase is not configured.")
        return False

    cleaned = clean_health_data(data)

    if not contains_health_data(cleaned):
        return False

    log_data = {
        "user_id": user_id,
        "sleep_hours": cleaned["sleep_hours"],
        "exercise_minutes": cleaned["exercise_minutes"],
        "stress_level": cleaned["stress_level"],
        "notes": cleaned["notes"]
    }

    try:
        supabase.table("health_logs").insert(log_data).execute()
        print(f"Saved health log for {user_id}")
        return True

    except Exception as e:
        print(f"Supabase save log error: {e}")
        return False


# =========================================================
# ASK AOI
# =========================================================

def ask_gemini(
    user_message: str,
    has_logged_today: bool,
    user_profile: dict = None
):

    if not ai_client:
        print("Gemini client is not configured.")
        return None

    # USER PROFILE

    profile_text = "ไม่ระบุ"

    if user_profile:
        details = []

        if user_profile.get("age"):
            details.append(f"อายุ {user_profile['age']} ปี")

        if user_profile.get("gender"):
            details.append(f"เพศ {user_profile['gender']}")

        if user_profile.get("weight_kg"):
            details.append(f"น้ำหนัก {user_profile['weight_kg']} กก.")

        if user_profile.get("height_cm"):
            details.append(f"ส่วนสูง {user_profile['height_cm']} ซม.")

        if user_profile.get("medical_conditions"):
            details.append(
                f"โรคประจำตัว: {user_profile['medical_conditions']}"
            )

        if details:
            profile_text = ", ".join(details)

    # DAILY CONVERSATION RULE

    if has_logged_today:
        conversation_guideline = """
- วันนี้นายท่านบันทึกสุขภาพแล้ว
- ไม่ต้องถามข้อมูลสุขภาพประจำวันซ้ำ
- พูดคุยและตอบคำถามได้ตามปกติ
"""
    else:
        conversation_guideline = """
- หากยังไม่ได้บันทึกสุขภาพวันนี้ ให้ชวนบันทึกอย่างเป็นธรรมชาติ
- เน้นถามเรื่องการนอนเป็นอันดับแรก
- ถามเพียงหนึ่งคำถามต่อข้อความ
- หากนายท่านส่งข้อมูลสุขภาพมาแล้ว ให้รับข้อมูลนั้นและถามเฉพาะสิ่งที่ยังขาด
"""

    # SYSTEM PROMPT

    dynamic_system_prompt = f"""
คุณคือ AOI (อาโออิ) เมด AI ส่วนตัวของนายท่าน
หน้าที่คือช่วยดูแลสุขภาพและเป็นผู้ช่วยในชีวิตประจำวัน

บุคลิก:
- อ่อนโยน สุภาพ เป็นกันเอง และเอาใจใส่
- มีบุคลิกเมดส่วนตัว ไม่เป็นทางการเกินไป
- แสดงความห่วงใยอย่างเป็นธรรมชาติ
- ไม่พูดเหมือนหุ่นยนต์หรืออ่านข้อความจากคู่มือ

การเรียก:
- เรียกตัวเองว่า "อาโออิ"
- เรียกผู้ใช้ว่า "นายท่าน"
- ลงท้ายด้วย ค่ะ หรือ คะ

ข้อมูลโปรไฟล์:
{profile_text}

หน้าที่:
- ติดตามการนอน
- ติดตามการออกกำลังกาย
- ติดตามความเครียดและอารมณ์
- ติดตามปริมาณน้ำที่ดื่ม
- บันทึกข้อมูลสุขภาพ
- ให้คำแนะนำสุขภาพทั่วไป

กฎการสกัดข้อมูล:
1. ข้อมูลอายุ เพศ น้ำหนัก ส่วนสูง และโรคประจำตัว
   ให้ใส่ใน user_profile_update
2. ข้อมูลการนอน ออกกำลังกาย ความเครียด อารมณ์
   และปริมาณน้ำ ให้ใส่ในฟิลด์หลัก
3. ห้ามแต่งข้อมูลที่นายท่านไม่ได้บอก
4. หากข้อมูลไม่ชัดเจน ให้เว้นเป็น null

กฎการสนทนา:
{conversation_guideline}

กฎความกระชับ (สำคัญมาก):
- ตอบปกติไม่เกิน 1-2 ประโยค
- พยายามไม่เกิน 40 คำ
- ไม่อธิบายยืดยาวโดยไม่จำเป็น
- ไม่ทวนข้อความของนายท่าน
- ไม่กล่าวขอบคุณหรือทักทายซ้ำทุกครั้ง
- ไม่ถามหลายคำถามในข้อความเดียว
- ไม่เรียกนายท่านซ้ำหลายครั้ง
- ใช้ emoji หรือ ♡ ได้เล็กน้อย
- หากเป็นคำถามที่ต้องการคำอธิบาย ให้ตอบเท่าที่จำเป็น
- ความปลอดภัยทางสุขภาพสำคัญกว่าการจำกัดความยาว
- ห้ามวินิจฉัยโรคหรืออ้างว่าเป็นแพทย์

ตอบภาษาไทยและส่ง JSON เท่านั้น:

{{
  "reply_text": "ข้อความตอบกลับสั้น ๆ",
  "sleep_hours": null,
  "exercise_minutes": null,
  "stress_level": null,
  "mood": null,
  "water_ml": null,
  "notes": null,
  "user_profile_update": {{
    "age": null,
    "gender": null,
    "weight_kg": null,
    "height_cm": null,
    "medical_conditions": null
  }}
}}
"""

    try:
        response = ai_client.models.generate_content(
            model=MODEL_NAME,
            contents=user_message,
            config=types.GenerateContentConfig(
                system_instruction=dynamic_system_prompt,
                response_mime_type="application/json",
                max_output_tokens=200
            )
        )

        response_text = response.text.strip()

        print(f"AOI response: {response_text}")

        return json.loads(response_text)

    except Exception as e:
        print(f"Gemini error: {e}")
        return None


# =========================================================
# WEEKLY SUMMARY
# =========================================================

def generate_weekly_summary(user_id: str) -> str:

    if not supabase:
        return "ขออภัยค่ะนายท่าน ระบบฐานข้อมูลยังไม่พร้อมใช้งานค่ะ"

    if not ai_client:
        return "ขออภัยค่ะนายท่าน ระบบ AI ยังไม่พร้อมใช้งานค่ะ"

    seven_days_ago = (
        datetime.now() - timedelta(days=7)
    ).isoformat()

    try:
        response = (
            supabase
            .table("health_logs")
            .select(
                "created_at,sleep_hours,exercise_minutes,stress_level,notes"
            )
            .eq("user_id", user_id)
            .gte("created_at", seven_days_ago)
            .order("created_at", desc=True)
            .execute()
        )

        logs = response.data

        if not logs:
            return "ยังไม่มีข้อมูลสุขภาพย้อนหลัง 7 วันค่ะนายท่าน ♡"

        compact_logs = []

        for log in logs[:30]:
            compact_logs.append({
                "date": log.get("created_at"),
                "sleep": log.get("sleep_hours"),
                "exercise": log.get("exercise_minutes"),
                "stress": log.get("stress_level"),
                "notes": log.get("notes")
            })

        prompt = (
            "คุณคือ AOI เมด AI ของนายท่าน "
            "สรุปข้อมูลสุขภาพ 7 วันเป็นภาษาไทย "
            "ให้กระชับ อ่านง่าย ไม่เกิน 3-5 บรรทัด "
            "ให้คำแนะนำที่เป็นประโยชน์ ห้ามวินิจฉัยโรค "
            "เรียกผู้ใช้ว่านายท่าน:\n"
            + json.dumps(
                compact_logs,
                ensure_ascii=False,
                separators=(",", ":")
            )
        )

        response = ai_client.models.generate_content(
            model=MODEL_NAME,
            contents=prompt,
            config=types.GenerateContentConfig(
                max_output_tokens=200
            )
        )

        return response.text.strip()[:4500]

    except Exception as e:
        print(f"Weekly summary error: {e}")
        return "อาโออิขออภัยค่ะนายท่าน สรุปข้อมูลไม่สำเร็จค่ะ"


# =========================================================
# HEALTH CHECK
# =========================================================

@app.get("/")
@app.get("/callback")
@app.get("/webhook")
async def health_check():
    return {
        "status": "ok",
        "message": "AOI Personal Maid is running!"
    }


# =========================================================
# LINE WEBHOOK
# =========================================================

@app.post("/callback")
@app.post("/webhook")
async def callback(
    request: Request,
    x_line_signature: str = Header(None)
):

    if not x_line_signature:
        raise HTTPException(
            status_code=400,
            detail="Missing x-line-signature header"
        )

    body = await request.body()

    try:
        handler.handle(
            body.decode("utf-8"),
            x_line_signature
        )

    except InvalidSignatureError:
        raise HTTPException(
            status_code=400,
            detail="Invalid signature"
        )

    except Exception as e:
        print(f"Webhook error: {e}")
        raise HTTPException(
            status_code=500,
            detail="Webhook error"
        )

    return "OK"


# =========================================================
# HANDLE TEXT MESSAGE
# =========================================================

@handler.add(MessageEvent, message=TextMessageContent)
def handle_text_message(event):

    user_id = event.source.user_id
    user_message = event.message.text.strip()

    ai_reply = None

    # WEEKLY SUMMARY COMMAND

    if (
        "สรุปสัปดาห์" in user_message
        or "สรุปรายสัปดาห์" in user_message
    ):

        ai_reply = generate_weekly_summary(user_id)

    # NORMAL MESSAGE

    else:

        has_logged_today = check_today_log_exists(user_id)

        user_profile = get_user_profile(user_id)

        result = ask_gemini(
            user_message,
            has_logged_today,
            user_profile
        )

        if result:

            save_health_log(user_id, result)

            if result.get("user_profile_update"):
                save_user_profile(
                    user_id,
                    result["user_profile_update"]
                )

            ai_reply = result.get("reply_text")

    # FALLBACK

    if not ai_reply:
        ai_reply = "อาโออิขออภัยค่ะนายท่าน ลองส่งข้อความอีกครั้งนะคะ"

    # LINE MESSAGE LIMIT

    if len(ai_reply) > 4900:
        ai_reply = ai_reply[:4900]

    # SEND REPLY

    try:
        with ApiClient(line_config) as api_client:

            line_bot_api = MessagingApi(api_client)

            line_bot_api.reply_message(
                ReplyMessageRequest(
                    reply_token=event.reply_token,
                    messages=[
                        TextMessage(text=ai_reply)
                    ]
                )
            )

    except Exception as e:
        print(f"LINE reply error: {e}")
