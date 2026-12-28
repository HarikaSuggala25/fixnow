"""
FixNow - Central Backend API (FastAPI + MongoDB Atlas)
======================================================
Production-ready backend microservice implementing:
1. Multi-tenant authentication (Customer & Service Provider) with MongoDB
2. GPS Geolocation & 2dsphere Geospatial Indexing (MongoDB)
3. Provider discovery with Haversine & MongoDB $geoWithin / $centerSphere
4. Provider Rate Card & Profile Management in MongoDB
5. Booking lifecycle management (Pending -> Accepted -> Completed)
6. Household Equipment Digital Twin persistence in MongoDB
7. Bidirectional Notification storage in MongoDB
8. Customer <-> Provider in-app chat endpoints
======================================================
"""

import os
import re
import math
import json
import base64
import secrets
import smtplib
import urllib.error
import urllib.request
import urllib.parse
from email.message import EmailMessage
from datetime import datetime, timedelta, timezone
from typing import List, Optional, Dict, Any
from fastapi import FastAPI, HTTPException, Query, status
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field, EmailStr

# Load environment variables if .env exists
try:
    from dotenv import load_dotenv
    load_dotenv()
except ImportError:
    pass

# Initialize FastAPI application
app = FastAPI(
    title="FixNow API with MongoDB",
    description="Decentralized Home Services Platform - MongoDB Engine",
    version="2.5.0"
)

# Enable CORS for local and cloud frontends
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# ---------------------------------------------------------------------------
# MongoDB Configuration & Resilient Fallback
# ---------------------------------------------------------------------------
MONGODB_URI = (os.getenv("MONGODB_URI") or os.getenv("MONGODB_URL") or "mongodb://127.0.0.1:27017/fixnow_db").strip()
DB_NAME = (os.getenv("DB_NAME") or "fixnow_db").strip()

mongo_client = None
db = None
mongo_notice = None

try:
    from pymongo import MongoClient, GEOSPHERE, ASCENDING
    if MONGODB_URI:
        mongo_client = MongoClient(MONGODB_URI, serverSelectionTimeoutMS=5000)
        mongo_client.admin.command('ping')
        db = mongo_client[DB_NAME]
        
        # Initialize MongoDB indexes
        db.users.create_index([("email", ASCENDING)], unique=True, sparse=True)
        db.users.create_index([("mobile", ASCENDING)], unique=True, sparse=True)
        db.users.create_index([("location", GEOSPHERE)])
        db.bookings.create_index([("requestId", ASCENDING)], unique=True)
        db.bookings.create_index([("customerId", ASCENDING)])
        db.bookings.create_index([("providerId", ASCENDING)])
        db.household_appliances.create_index([("id", ASCENDING)], unique=True)
        db.notifications.create_index([("id", ASCENDING)], unique=True)
        db.chat_messages.create_index([("requestId", ASCENDING)])
        db.otp_codes.create_index([("identifier", ASCENDING), ("purpose", ASCENDING)])
        
        print("[SUCCESS] Successfully connected to MongoDB. 2dsphere and unique indexes active.")
except Exception as e:
    mongo_notice = type(e).__name__
    print(f"[INFO] MongoDB server notice: {e}. Active mode: High-availability in-memory document store.")
    db = None

# In-memory document fallback if MongoDB server is offline
MEMORY_DB: Dict[str, List[Dict[str, Any]]] = {
    "users": [],
    "bookings": [],
    "household_appliances": [],
    "notifications": [],
    "chat_messages": [],
    "otp_codes": []
}

# ---------------------------------------------------------------------------
# Pydantic Schemas
# ---------------------------------------------------------------------------

class CustomerRegisterModel(BaseModel):
    full_name: str
    mobile: str
    email: EmailStr
    password: str
    location: Optional[str] = ""
    latitude: Optional[float] = None
    longitude: Optional[float] = None

class RateCardItem(BaseModel):
    service: str
    price: str
    description: Optional[str] = ""

class ProviderRegisterModel(BaseModel):
    full_name: str
    mobile: str
    email: EmailStr
    password: str
    service_category: str
    service_title: Optional[str] = None
    experience_years: Optional[int] = 5
    address: str
    service_area: Optional[str] = ""
    city: Optional[str] = "Local Area"
    pincode: Optional[str] = ""
    latitude: float = 17.4400
    longitude: float = 78.4980
    service_radius: int = 10
    short_description: Optional[str] = ""
    pricing: Optional[List[Dict[str, Any]]] = None

class LoginModel(BaseModel):
    email_or_mobile: str
    password: str
    role: Optional[str] = None

class OtpSendModel(BaseModel):
    identifier: str
    channel: str = "email"  # email | sms
    purpose: str = "reset_password"  # reset_password | email_login
    role: Optional[str] = None

class OtpLoginVerifyModel(BaseModel):
    email: str
    otp: str
    role: Optional[str] = None

class PasswordResetModel(BaseModel):
    identifier: str
    otp: str
    new_password: str
    confirm_password: str
    role: Optional[str] = None

class DirectEmailLoginModel(BaseModel):
    email: str
    device_token: str
    role: Optional[str] = None

class BookingCreateModel(BaseModel):
    customer_id: Optional[str] = None
    customer_name: str
    customer_phone: str
    customer_address: str
    provider_id: str
    provider_name: str
    provider_phone: Optional[str] = None
    service_category: str
    sub_service: Optional[str] = "Standard Service"
    date: str
    time_slot: str
    problem_desc: Optional[str] = ""

class StatusUpdateModel(BaseModel):
    status: str  # Pending, Accepted, Rejected, Completed, Cancelled

class RateCardUpdateModel(BaseModel):
    pricing: List[Dict[str, Any]]

class ApplianceModel(BaseModel):
    id: Optional[str] = None
    customer_id: Optional[str] = None
    name: str
    type: str
    brand_model: Optional[str] = ""
    installed_date: str
    last_service_date: Optional[str] = None
    usage_level: Optional[str] = "moderate"
    status: Optional[str] = "Good Condition"
    health_score: Optional[int] = 100
    ai_recommendation: Optional[str] = ""

class NotificationModel(BaseModel):
    target_role: str  # customer | provider
    target_user_id: Optional[str] = None
    target_phone: Optional[str] = None
    booking_id: Optional[str] = None
    title: str
    message: str
    type: Optional[str] = "info"
    action: Optional[str] = "bookings"

class ChatMessageModel(BaseModel):
    request_id: str
    customer_id: str
    provider_id: str
    sender_role: str  # customer | provider
    sender_name: str
    message: str

# ---------------------------------------------------------------------------
# Geodesic Calculation Helper
# ---------------------------------------------------------------------------

def haversine_distance(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    R = 6371.0  # Earth radius in kilometers
    dlat = math.radians(lat2 - lat1)
    dlon = math.radians(lon2 - lon1)
    a = (math.sin(dlat / 2) ** 2 +
         math.cos(math.radians(lat1)) * math.cos(math.radians(lat2)) *
         math.sin(dlon / 2) ** 2)
    c = 2 * math.atan2(math.sqrt(a), math.sqrt(1 - a))
    return round(R * c, 2)

# ---------------------------------------------------------------------------
# System Status & Frontend Root Route
# ---------------------------------------------------------------------------

@app.get("/api/v1/health")
def health_check():
    has_brevo = bool((os.getenv("BREVO_API_KEY") or "").strip())
    has_resend = bool((os.getenv("RESEND_API_KEY") or "").strip())
    has_smtp = bool((os.getenv("SMTP_USER") or os.getenv("SMPT_USER") or "").strip() and (os.getenv("SMTP_PASS") or os.getenv("SMPT_PASS") or "").strip())
    has_fast2sms = bool((os.getenv("FAST2SMS_API_KEY") or "").strip())
    has_twilio = bool((os.getenv("TWILIO_ACCOUNT_SID") or "").strip() and (os.getenv("TWILIO_AUTH_TOKEN") or "").strip())
    has_mongo_env = bool((os.getenv("MONGODB_URI") or os.getenv("MONGODB_URL") or "").strip())

    email_mode = "Brevo HTTPS API" if has_brevo else ("Resend HTTPS API" if has_resend else ("SMTP (Port 587/465)" if has_smtp else "Not configured"))
    sms_mode = "Fast2SMS HTTPS API" if has_fast2sms else ("Twilio HTTPS API" if has_twilio else "Not configured")

    return {
        "app": "FixNow MongoDB Backend Service",
        "version": "2.5.1",
        "status": "online",
        "database": "MongoDB (Active Connection)" if db is not None else "In-Memory Resilient Store",
        "databaseName": DB_NAME,
        "mongoEnvConfigured": has_mongo_env,
        "mongoNotice": mongo_notice if db is None else None,
        "emailTransport": email_mode,
        "smsTransport": sms_mode
    }

@app.get("/")
def root():
    from fastapi.responses import FileResponse
    # Look for index.html in parent or current directory
    parent = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    index_path = os.path.join(parent, "index.html")
    if not os.path.exists(index_path):
        index_path = os.path.abspath("index.html")
    if os.path.exists(index_path):
        return FileResponse(index_path)
    return health_check()

# ---------------------------------------------------------------------------
# 1. Authentication, Real Email/SMS OTP & Direct Email Login Endpoints
# ---------------------------------------------------------------------------

def _sanitize_user_for_client(user_doc: Dict[str, Any]) -> Dict[str, Any]:
    clean = dict(user_doc)
    clean.pop("_id", None)
    clean.pop("trustedTokens", None)
    return clean

def _validate_password_policy(password: str, confirm_password: str):
    if len(password or "") < 8:
        raise HTTPException(status_code=400, detail="Password must be at least 8 characters long.")
    if not re.search(r"[A-Z]", password):
        raise HTTPException(status_code=400, detail="Password must contain at least 1 uppercase letter (A-Z).")
    if not re.search(r"[a-z]", password):
        raise HTTPException(status_code=400, detail="Password must contain at least 1 lowercase letter (a-z).")
    if not re.search(r"[0-9]", password):
        raise HTTPException(status_code=400, detail="Password must contain at least 1 number (0-9).")
    if not re.search(r"[!@#$%^&*()_+\-=\[\]{};':\"\\|,.<>\/?~`]", password):
        raise HTTPException(status_code=400, detail="Password must contain at least 1 special character (@, #, $, etc.).")
    if password != confirm_password:
        raise HTTPException(status_code=400, detail="Confirm password must match password.")

def _find_user(identifier: str, role: Optional[str] = None) -> Optional[Dict[str, Any]]:
    clean_id = (identifier or "").strip().lower()
    clean_mobile = "".join(filter(str.isdigit, clean_id))
    if not clean_id:
        return None

    if db is not None:
        or_clauses: List[Dict[str, Any]] = [{"email": clean_id}]
        if clean_mobile:
            or_clauses.append({"mobile": clean_mobile})
        query: Dict[str, Any] = {"$or": or_clauses}
        if role:
            query["role"] = role
        user = db.users.find_one(query)
        if user:
            user.pop("_id", None)
        return user

    for u in MEMORY_DB["users"]:
        matches_ident = (u.get("email", "").lower() == clean_id) or (clean_mobile and u.get("mobile") == clean_mobile)
        matches_role = (not role or u.get("role") == role)
        if matches_ident and matches_role:
            return u
    return None

def _issue_device_token(user_id: str) -> str:
    token = secrets.token_urlsafe(32)
    if db is not None:
        existing = db.users.find_one({"id": user_id}) or {}
        tokens = list(existing.get("trustedTokens") or [])
        tokens.append(token)
        db.users.update_one(
            {"id": user_id},
            {"$set": {"trustedTokens": tokens[-5:], "firstLoginCompleted": True}}
        )
    else:
        for u in MEMORY_DB["users"]:
            if u.get("id") == user_id:
                tokens = list(u.get("trustedTokens") or [])
                tokens.append(token)
                u["trustedTokens"] = tokens[-5:]
                u["firstLoginCompleted"] = True
                break
    return token

def _mask_target(target: str, channel: str) -> str:
    if channel == "email" and "@" in target:
        local, dom = target.split("@", 1)
        head = local[:2] if len(local) >= 2 else local[:1]
        return f"{head}***@{dom}"
    digits = "".join(filter(str.isdigit, target))
    if len(digits) >= 4:
        return f"******{digits[-4:]}"
    return "***"

def _send_email_otp(recipient_email: str, otp_code: str, purpose: str) -> Dict[str, Any]:
    subject = "FixNow Password Reset Verification Code" if purpose == "reset_password" else "FixNow Direct Email Login Code"
    action_label = "reset your FixNow password" if purpose == "reset_password" else "sign in to your FixNow account"
    text_body = (
        f"Hello,\n\nYour FixNow verification code to {action_label} is: {otp_code}\n\n"
        f"This code expires in 10 minutes. Do not share it with anyone.\n\n- FixNow Team"
    )
    html_body = f"""
        <div style="font-family: Arial, sans-serif; max-width: 480px; margin: 0 auto; padding: 20px; border: 1px solid #e2e8f0; border-radius: 12px;">
          <h2 style="color: #1e40af; margin-top: 0;">FixNow Verification Code</h2>
          <p style="color: #334155; font-size: 15px;">Use the 6-digit code below to {action_label}:</p>
          <div style="background: #eff6ff; border: 1px dashed #2563eb; border-radius: 10px; padding: 16px; text-align: center; margin: 18px 0;">
            <span style="font-size: 28px; font-weight: 700; letter-spacing: 6px; color: #0f172a;">{otp_code}</span>
          </div>
          <p style="color: #64748b; font-size: 13px;">This code is valid for 10 minutes. If you did not request this, you can safely ignore this email.</p>
        </div>
    """

    # 1. Brevo HTTPS REST API (Port 443 - works on Render Free Tier)
    brevo_key = (os.getenv("BREVO_API_KEY") or "").strip()
    if brevo_key:
        sender_email = (os.getenv("BREVO_SENDER_EMAIL") or os.getenv("SMTP_USER") or os.getenv("SMPT_USER") or "").strip()
        if not sender_email:
            return {"sent": False, "configured": False, "error": "Set BREVO_SENDER_EMAIL (or SMTP_USER) to a verified sender email in Brevo."}
        try:
            payload = json.dumps({
                "sender": {"name": "FixNow", "email": sender_email},
                "to": [{"email": recipient_email}],
                "subject": subject,
                "htmlContent": html_body,
                "textContent": text_body
            }).encode("utf-8")
            req = urllib.request.Request(
                "https://api.brevo.com/v3/smtp/email",
                data=payload,
                headers={"accept": "application/json", "api-key": brevo_key, "content-type": "application/json"},
                method="POST"
            )
            with urllib.request.urlopen(req, timeout=12) as resp:
                if 200 <= resp.status < 300:
                    return {"sent": True, "configured": True}
            return {"sent": False, "configured": True, "error": "Brevo API returned a non-2xx status."}
        except urllib.error.HTTPError as he:
            err_detail = he.read().decode("utf-8", errors="ignore")
            return {"sent": False, "configured": True, "error": f"Brevo HTTP {he.code}: {err_detail or he.reason}"}
        except Exception as exc:
            return {"sent": False, "configured": True, "error": f"Brevo email delivery failed: {exc}"}

    # 2. Resend HTTPS REST API (Port 443 - works on Render Free Tier)
    resend_key = (os.getenv("RESEND_API_KEY") or "").strip()
    if resend_key:
        resend_from = (os.getenv("RESEND_FROM") or os.getenv("SMTP_FROM") or os.getenv("SMPT_FROM") or "FixNow <onboarding@resend.dev>").strip()
        try:
            payload = json.dumps({
                "from": resend_from,
                "to": [recipient_email],
                "subject": subject,
                "html": html_body,
                "text": text_body
            }).encode("utf-8")
            req = urllib.request.Request(
                "https://api.resend.com/emails",
                data=payload,
                headers={"Authorization": f"Bearer {resend_key}", "Content-Type": "application/json"},
                method="POST"
            )
            with urllib.request.urlopen(req, timeout=12) as resp:
                if 200 <= resp.status < 300:
                    return {"sent": True, "configured": True}
            return {"sent": False, "configured": True, "error": "Resend API returned a non-2xx status."}
        except urllib.error.HTTPError as he:
            err_detail = he.read().decode("utf-8", errors="ignore")
            return {"sent": False, "configured": True, "error": f"Resend HTTP {he.code}: {err_detail or he.reason}"}
        except Exception as exc:
            return {"sent": False, "configured": True, "error": f"Resend email delivery failed: {exc}"}

    # 3. SMTP Fallback (Works locally or on paid Render plans; Render Free tier blocks ports 25/465/587)
    smtp_host = (os.getenv("SMTP_HOST") or os.getenv("SMPT_HOST") or "smtp.gmail.com").strip()
    smtp_port = int((os.getenv("SMTP_PORT") or os.getenv("SMPT_PORT") or "587").strip())
    smtp_user = (os.getenv("SMTP_USER") or os.getenv("SMPT_USER") or "").strip()
    smtp_pass = (os.getenv("SMTP_PASS") or os.getenv("SMPT_PASS") or "").strip()
    if "gmail" in smtp_host.lower() and len(smtp_pass.replace(" ", "")) == 16:
        smtp_pass = smtp_pass.replace(" ", "")
    smtp_from = (os.getenv("SMTP_FROM") or os.getenv("SMPT_FROM") or smtp_user).strip() or smtp_user

    if not smtp_user or not smtp_pass:
        return {
            "sent": False,
            "configured": False,
            "error": "Email OTP service is not configured yet. Add BREVO_API_KEY (recommended on Render Free tier) or SMTP_USER/SMTP_PASS in environment variables."
        }

    msg = EmailMessage()
    msg["Subject"] = subject
    msg["From"] = smtp_from
    msg["To"] = recipient_email
    msg.set_content(text_body)
    msg.add_alternative(html_body, subtype="html")

    try:
        with smtplib.SMTP(smtp_host, smtp_port, timeout=10) as server:
            server.ehlo()
            server.starttls()
            server.ehlo()
            server.login(smtp_user, smtp_pass)
            server.send_message(msg)
        return {"sent": True, "configured": True}
    except (TimeoutError, OSError) as exc:
        return {
            "sent": False,
            "configured": True,
            "error": f"SMTP connection blocked/timed out ({exc}). Render Free instances block outbound SMTP ports 465/587 — set BREVO_API_KEY (free HTTPS email API) in Render Environment to send emails over port 443."
        }
    except Exception as exc:
        return {"sent": False, "configured": True, "error": f"SMTP email delivery failed: {exc}"}

def _send_sms_otp(mobile_digits: str, otp_code: str, purpose: str) -> Dict[str, Any]:
    fast2sms_key = os.getenv("FAST2SMS_API_KEY", "").strip()
    twilio_sid = os.getenv("TWILIO_ACCOUNT_SID", "").strip()
    twilio_token = os.getenv("TWILIO_AUTH_TOKEN", "").strip()
    twilio_from = os.getenv("TWILIO_PHONE_NUMBER", "").strip()

    action_text = "password reset" if purpose == "reset_password" else "login"
    sms_body = f"Your FixNow {action_text} OTP code is {otp_code}. Valid for 10 minutes."

    if fast2sms_key:
        try:
            payload = json.dumps({
                "route": "q",
                "message": sms_body,
                "language": "english",
                "flash": 0,
                "numbers": mobile_digits[-10:]
            }).encode("utf-8")
            req = urllib.request.Request(
                "https://www.fast2sms.com/dev/bulkV2",
                data=payload,
                headers={"authorization": fast2sms_key, "Content-Type": "application/json"},
                method="POST"
            )
            with urllib.request.urlopen(req, timeout=10) as resp:
                raw_resp = resp.read().decode("utf-8", errors="ignore")
                try:
                    parsed = json.loads(raw_resp)
                except Exception:
                    parsed = {}
                if 200 <= resp.status < 300 and parsed.get("return") is not False:
                    return {"sent": True, "configured": True}
                msg_detail = parsed.get("message") or raw_resp or "Fast2SMS rejected the SMS request."
                return {"sent": False, "configured": True, "error": f"Fast2SMS rejected request: {msg_detail}"}
        except urllib.error.HTTPError as he:
            raw_err = he.read().decode("utf-8", errors="ignore")
            try:
                err_json = json.loads(raw_err)
                err_msg = err_json.get("message") or raw_err
            except Exception:
                err_msg = raw_err or he.reason
            return {"sent": False, "configured": True, "error": f"Fast2SMS HTTP {he.code}: {err_msg}"}
        except Exception as exc:
            return {"sent": False, "configured": True, "error": f"Fast2SMS delivery failed: {exc}"}

    if twilio_sid and twilio_token and twilio_from:
        try:
            to_num = mobile_digits if mobile_digits.startswith("+") else (
                f"+91{mobile_digits}" if len(mobile_digits) == 10 else f"+{mobile_digits}"
            )
            form_data = urllib.parse.urlencode({
                "To": to_num,
                "From": twilio_from,
                "Body": sms_body
            }).encode("utf-8")
            auth_b64 = base64.b64encode(f"{twilio_sid}:{twilio_token}".encode("utf-8")).decode("ascii")
            req = urllib.request.Request(
                f"https://api.twilio.com/2010-04-01/Accounts/{twilio_sid}/Messages.json",
                data=form_data,
                headers={"Authorization": f"Basic {auth_b64}"},
                method="POST"
            )
            with urllib.request.urlopen(req, timeout=10) as resp:
                if 200 <= resp.status < 300:
                    return {"sent": True, "configured": True}
            return {"sent": False, "configured": True, "error": "Twilio SMS gateway returned a non-2xx response."}
        except urllib.error.HTTPError as he:
            raw_err = he.read().decode("utf-8", errors="ignore")
            return {"sent": False, "configured": True, "error": f"Twilio HTTP {he.code}: {raw_err or he.reason}"}
        except Exception as exc:
            return {"sent": False, "configured": True, "error": f"Twilio SMS delivery failed: {exc}"}

    return {
        "sent": False,
        "configured": False,
        "error": "SMS OTP service is not configured on the server yet. Set FAST2SMS_API_KEY or TWILIO_ACCOUNT_SID/TWILIO_AUTH_TOKEN/TWILIO_PHONE_NUMBER in server environment variables."
    }

def _save_otp_record(record: Dict[str, Any]):
    if db is not None:
        db.otp_codes.delete_many({
            "userId": record["userId"],
            "purpose": record["purpose"],
            "used": False
        })
        db.otp_codes.insert_one(record)
    else:
        MEMORY_DB["otp_codes"] = [
            o for o in MEMORY_DB["otp_codes"]
            if not (o["userId"] == record["userId"] and o["purpose"] == record["purpose"] and not o.get("used"))
        ]
        MEMORY_DB["otp_codes"].append(record)

def _verify_otp_record(user_id: str, purpose: str, otp_code: str) -> bool:
    now_iso = datetime.now(timezone.utc).isoformat()
    clean_otp = (otp_code or "").strip()

    if db is not None:
        rec = db.otp_codes.find_one({"userId": user_id, "purpose": purpose, "used": False})
        if not rec:
            raise HTTPException(status_code=400, detail="No active verification code found. Please request a new code.")
        if rec.get("attempts", 0) >= 5:
            raise HTTPException(status_code=429, detail="Too many wrong attempts. Please request a new code.")
        if rec.get("expiresAt", "") < now_iso:
            raise HTTPException(status_code=400, detail="Verification code expired. Please request a new code.")
        if not secrets.compare_digest(str(rec.get("otp", "")), clean_otp):
            db.otp_codes.update_one({"_id": rec["_id"]}, {"$inc": {"attempts": 1}})
            raise HTTPException(status_code=400, detail="Incorrect verification code. Please check and try again.")
        db.otp_codes.update_one({"_id": rec["_id"]}, {"$set": {"used": True}})
        return True

    rec = next((o for o in MEMORY_DB["otp_codes"] if o["userId"] == user_id and o["purpose"] == purpose and not o.get("used")), None)
    if not rec:
        raise HTTPException(status_code=400, detail="No active verification code found. Please request a new code.")
    if rec.get("attempts", 0) >= 5:
        raise HTTPException(status_code=429, detail="Too many wrong attempts. Please request a new code.")
    if rec.get("expiresAt", "") < now_iso:
        raise HTTPException(status_code=400, detail="Verification code expired. Please request a new code.")
    if not secrets.compare_digest(str(rec.get("otp", "")), clean_otp):
        rec["attempts"] = rec.get("attempts", 0) + 1
        raise HTTPException(status_code=400, detail="Incorrect verification code. Please check and try again.")
    rec["used"] = True
    return True

@app.post("/api/v1/auth/customer/register", status_code=status.HTTP_201_CREATED)
def register_customer(payload: CustomerRegisterModel):
    clean_email = payload.email.strip().lower()
    clean_mobile = "".join(filter(str.isdigit, payload.mobile))

    new_user = {
        "id": f"cust-{int(datetime.now().timestamp() * 1000)}",
        "role": "customer",
        "fullName": payload.full_name,
        "mobile": clean_mobile,
        "email": clean_email,
        "password": payload.password,
        "location": payload.location or "",
        "latitude": payload.latitude,
        "longitude": payload.longitude,
        "firstLoginCompleted": True,
        "trustedTokens": [],
        "createdAt": datetime.now().isoformat()
    }

    if db is not None:
        if db.users.find_one({"$or": [{"email": clean_email}, {"mobile": clean_mobile}]}):
            raise HTTPException(status_code=400, detail="An account with this email or mobile number already exists.")
        db.users.insert_one(new_user)
    else:
        for u in MEMORY_DB["users"]:
            if u["email"] == clean_email or u["mobile"] == clean_mobile:
                raise HTTPException(status_code=400, detail="An account with this email or mobile number already exists.")
        MEMORY_DB["users"].append(new_user)

    device_token = _issue_device_token(new_user["id"])
    return {"success": True, "user": _sanitize_user_for_client(new_user), "deviceToken": device_token}

@app.post("/api/v1/auth/provider/register", status_code=status.HTTP_201_CREATED)
def register_provider(payload: ProviderRegisterModel):
    clean_email = payload.email.strip().lower()
    clean_mobile = "".join(filter(str.isdigit, payload.mobile))
    provider_id = f"prov-{int(datetime.now().timestamp() * 1000)}"

    new_provider = {
        "id": provider_id,
        "role": "provider",
        "fullName": payload.full_name,
        "mobile": clean_mobile,
        "phoneNumber": clean_mobile,
        "email": clean_email,
        "password": payload.password,
        "serviceCategory": payload.service_category.lower(),
        "serviceTitle": payload.service_title or f"{payload.service_category.replace('-', ' ').title()} Specialist",
        "experienceYears": payload.experience_years or 5,
        "address": payload.address,
        "serviceArea": payload.service_area or "",
        "city": payload.city or "Local Area",
        "pincode": payload.pincode or "",
        "latitude": payload.latitude,
        "longitude": payload.longitude,
        "location": {
            "type": "Point",
            "coordinates": [payload.longitude, payload.latitude]  # GeoJSON: [lng, lat]
        },
        "serviceRadius": payload.service_radius,
        "shortDescription": payload.short_description or "",
        "pricing": payload.pricing or [],  # Strict: Provider manually enters custom rate card
        "rating": 5.0,
        "reviewsCount": 0,
        "completedJobs": 0,
        "availability": "available",
        "workingHours": "8:00 AM - 7:00 PM",
        "firstLoginCompleted": True,
        "trustedTokens": [],
        "createdAt": datetime.now().isoformat()
    }

    if db is not None:
        if db.users.find_one({"$or": [{"email": clean_email}, {"mobile": clean_mobile}]}):
            raise HTTPException(status_code=400, detail="An account with this email or mobile number already exists.")
        db.users.insert_one(new_provider)
    else:
        for u in MEMORY_DB["users"]:
            if u["email"] == clean_email or u["mobile"] == clean_mobile:
                raise HTTPException(status_code=400, detail="An account with this email or mobile number already exists.")
        MEMORY_DB["users"].append(new_provider)

    device_token = _issue_device_token(provider_id)
    return {"success": True, "provider": _sanitize_user_for_client(new_provider), "deviceToken": device_token}

@app.post("/api/v1/auth/login")
def login(payload: LoginModel):
    clean_id = payload.email_or_mobile.strip().lower()
    clean_mobile = "".join(filter(str.isdigit, clean_id))
    user = None

    if db is not None:
        query = {
            "$or": [
                {"email": clean_id},
                {"mobile": clean_mobile if clean_mobile else clean_id}
            ],
            "password": payload.password
        }
        if payload.role:
            query["role"] = payload.role
        user = db.users.find_one(query)
    else:
        for u in MEMORY_DB["users"]:
            matches_ident = (u["email"].lower() == clean_id) or (clean_mobile and u["mobile"] == clean_mobile)
            matches_pass = (u["password"] == payload.password)
            matches_role = (not payload.role or u.get("role") == payload.role)
            if matches_ident and matches_pass and matches_role:
                user = u
                break

    if not user:
        raise HTTPException(status_code=401, detail="Invalid email/mobile or password. Please try again.")

    device_token = _issue_device_token(user["id"])
    return {
        "success": True,
        "user": _sanitize_user_for_client(user),
        "deviceToken": device_token,
        "redirectUrl": "provider-dashboard.html" if user.get("role") == "provider" else "index.html"
    }

@app.post("/api/v1/auth/otp/send")
def send_auth_otp(payload: OtpSendModel):
    channel = (payload.channel or "email").strip().lower()
    purpose = (payload.purpose or "reset_password").strip().lower()
    if channel not in ("email", "sms"):
        raise HTTPException(status_code=400, detail="Unsupported verification channel. Choose email or sms.")

    user = _find_user(payload.identifier, payload.role)
    if not user:
        raise HTTPException(status_code=404, detail="No registered account found with this email or mobile number.")

    otp_code = str(secrets.randbelow(900000) + 100000)
    target = user.get("email", "") if channel == "email" else user.get("mobile", "")
    if not target:
        raise HTTPException(status_code=400, detail=f"No {channel} contact is registered on this account.")

    delivery = _send_email_otp(target, otp_code, purpose) if channel == "email" else _send_sms_otp(target, otp_code, purpose)
    if not delivery.get("sent"):
        status_code = 503 if not delivery.get("configured") else 502
        raise HTTPException(status_code=status_code, detail=delivery.get("error", "OTP delivery failed."))

    expires_at = (datetime.now(timezone.utc) + timedelta(minutes=10)).isoformat()
    _save_otp_record({
        "userId": user["id"],
        "identifier": target,
        "channel": channel,
        "purpose": purpose,
        "otp": otp_code,
        "attempts": 0,
        "used": False,
        "expiresAt": expires_at,
        "createdAt": datetime.now(timezone.utc).isoformat()
    })

    masked = _mask_target(target, channel)
    return {
        "success": True,
        "channel": channel,
        "maskedTarget": masked,
        "message": f"Verification code sent to {masked}. Check your {'email inbox' if channel == 'email' else 'SMS messages'}."
    }

@app.post("/api/v1/auth/otp/verify-login")
def verify_otp_login(payload: OtpLoginVerifyModel):
    user = _find_user(payload.email, payload.role)
    if not user:
        raise HTTPException(status_code=404, detail="No registered account found with this email.")

    _verify_otp_record(user["id"], "email_login", payload.otp)
    device_token = _issue_device_token(user["id"])
    return {
        "success": True,
        "user": _sanitize_user_for_client(user),
        "deviceToken": device_token,
        "redirectUrl": "provider-dashboard.html" if user.get("role") == "provider" else "index.html"
    }

@app.post("/api/v1/auth/password/reset")
def reset_password_with_otp(payload: PasswordResetModel):
    _validate_password_policy(payload.new_password, payload.confirm_password)
    user = _find_user(payload.identifier, payload.role)
    if not user:
        raise HTTPException(status_code=404, detail="No registered account found with this email or mobile number.")

    _verify_otp_record(user["id"], "reset_password", payload.otp)

    if db is not None:
        db.users.update_one({"id": user["id"]}, {"$set": {"password": payload.new_password}})
    else:
        for u in MEMORY_DB["users"]:
            if u.get("id") == user["id"]:
                u["password"] = payload.new_password
                break

    return {
        "success": True,
        "message": "Password reset successfully! You can now log in with your new password."
    }

@app.post("/api/v1/auth/direct-email-login")
def direct_email_login(payload: DirectEmailLoginModel):
    user = _find_user(payload.email, payload.role)
    if not user:
        raise HTTPException(status_code=404, detail="No registered account found with this email.")

    trusted_tokens = list(user.get("trustedTokens") or [])
    matched = any(secrets.compare_digest(str(t), str(payload.device_token or "")) for t in trusted_tokens)
    if not matched or not user.get("firstLoginCompleted"):
        raise HTTPException(
            status_code=401,
            detail="First-time verification required on this device. Please sign in with Password or Email OTP."
        )

    return {
        "success": True,
        "user": _sanitize_user_for_client(user),
        "redirectUrl": "provider-dashboard.html" if user.get("role") == "provider" else "index.html"
    }

# ---------------------------------------------------------------------------
# 2. Providers Geospatial Discovery & Rate Card Endpoints
# ---------------------------------------------------------------------------

@app.get("/api/v1/providers/nearby")
def get_nearby_providers(
    lat: float = Query(..., description="Customer latitude"),
    lng: float = Query(..., description="Customer longitude"),
    radius_km: float = Query(25.0, description="Customer search radius in km"),
    category: Optional[str] = Query(None, description="Service category")
):
    results = []
    providers_source = []

    if db is not None:
        radians = radius_km / 6378.1
        geo_query: Dict[str, Any] = {
            "role": "provider",
            "location": {
                "$geoWithin": {
                    "$centerSphere": [[lng, lat], radians]
                }
            }
        }
        if category and category != "all":
            norm_cat = "beautician" if category in ["salon", "beauty", "beautician"] else category.lower()
            geo_query["serviceCategory"] = norm_cat

        cursor = db.users.find(geo_query)
        for doc in cursor:
            doc.pop("_id", None)
            providers_source.append(doc)
    else:
        for u in MEMORY_DB["users"]:
            if u.get("role") == "provider":
                providers_source.append(u)

    for p in providers_source:
        p_cat = p.get("serviceCategory", "").lower()
        if category and category != "all":
            target_cat = "beautician" if category in ["salon", "beauty", "beautician"] else category.lower()
            if target_cat != p_cat:
                continue

        p_lat = p.get("latitude", 17.4400)
        p_lng = p.get("longitude", 78.4980)
        dist = haversine_distance(lat, lng, p_lat, p_lng)

        prov_coverage = p.get("serviceRadius", 10)
        if dist <= prov_coverage and dist <= radius_km:
            p_copy = dict(p)
            p_copy["distanceKm"] = dist
            p_copy["name"] = p.get("fullName", "Service Specialist")
            results.append(p_copy)

    results.sort(key=lambda x: x["distanceKm"])

    return {
        "count": len(results),
        "customerCoords": {"lat": lat, "lng": lng},
        "providers": results
    }

@app.put("/api/v1/providers/{provider_id}/rate-card")
def update_provider_rate_card(provider_id: str, payload: RateCardUpdateModel):
    if db is not None:
        res = db.users.update_one({"id": provider_id, "role": "provider"}, {"$set": {"pricing": payload.pricing}})
        if res.matched_count == 0:
            raise HTTPException(status_code=404, detail="Provider not found.")
    else:
        matched = False
        for u in MEMORY_DB["users"]:
            if u["id"] == provider_id and u["role"] == "provider":
                u["pricing"] = payload.pricing
                matched = True
                break
        if not matched:
            raise HTTPException(status_code=404, detail="Provider not found.")

    return {"success": True, "message": "Rate card updated successfully in MongoDB.", "pricing": payload.pricing}

# ---------------------------------------------------------------------------
# 3. Booking Lifecycle Management Endpoints (Permanent MongoDB Storage)
# ---------------------------------------------------------------------------

@app.post("/api/v1/bookings", status_code=status.HTTP_201_CREATED)
def create_booking(payload: BookingCreateModel):
    booking_id = f"FN-{int(datetime.now().timestamp() * 1000) % 1000000:06d}"
    new_booking = {
        "requestId": booking_id,
        "customerId": payload.customer_id or f"cust-{int(datetime.now().timestamp())}",
        "customerName": payload.customer_name,
        "customerPhone": payload.customer_phone,
        "customerAddress": payload.customer_address,
        "providerId": payload.provider_id,
        "providerName": payload.provider_name,
        "providerPhone": payload.provider_phone,
        "serviceCategory": payload.service_category,
        "subService": payload.sub_service or "Standard Service",
        "date": payload.date,
        "timeSlot": payload.time_slot,
        "problemDesc": payload.problem_desc or "Booked via FixNow",
        "status": "Pending",
        "createdAt": datetime.now().isoformat()
    }

    if db is not None:
        db.bookings.insert_one(new_booking)
        new_booking.pop("_id", None)
    else:
        MEMORY_DB["bookings"].append(new_booking)

    return {"success": True, "booking": new_booking}

@app.get("/api/v1/bookings")
def get_bookings(
    customer_id: Optional[str] = None,
    provider_id: Optional[str] = None,
    status_filter: Optional[str] = None
):
    query: Dict[str, Any] = {}
    if customer_id:
        query["customerId"] = customer_id
    if provider_id:
        query["providerId"] = provider_id
    if status_filter:
        query["status"] = status_filter

    if db is not None:
        items = list(db.bookings.find(query).sort("createdAt", -1))
        for item in items:
            item.pop("_id", None)
        return {"bookings": items}
    else:
        filtered = MEMORY_DB["bookings"]
        if customer_id:
            filtered = [b for b in filtered if b.get("customerId") == customer_id]
        if provider_id:
            filtered = [b for b in filtered if b.get("providerId") == provider_id]
        if status_filter:
            filtered = [b for b in filtered if b.get("status") == status_filter]
        return {"bookings": list(reversed(filtered))}

@app.patch("/api/v1/bookings/{request_id}/status")
def update_booking_status(request_id: str, payload: StatusUpdateModel):
    if db is not None:
        res = db.bookings.update_one({"requestId": request_id}, {"$set": {"status": payload.status}})
        if res.matched_count == 0:
            raise HTTPException(status_code=404, detail="Booking request not found.")
    else:
        matched = False
        for b in MEMORY_DB["bookings"]:
            if b["requestId"] == request_id:
                b["status"] = payload.status
                matched = True
                break
        if not matched:
            raise HTTPException(status_code=404, detail="Booking request not found.")

    return {"success": True, "requestId": request_id, "newStatus": payload.status}

# ---------------------------------------------------------------------------
# 4. Household Equipment Digital Twin Endpoints
# ---------------------------------------------------------------------------

@app.get("/api/v1/household/appliances")
def get_household_appliances(customer_id: Optional[str] = None):
    query = {"customerId": customer_id} if customer_id else {}
    if db is not None:
        items = list(db.household_appliances.find(query))
        for item in items:
            item.pop("_id", None)
        return {"appliances": items}
    else:
        filtered = MEMORY_DB["household_appliances"]
        if customer_id:
            filtered = [a for a in filtered if a.get("customerId") == customer_id]
        return {"appliances": filtered}

@app.post("/api/v1/household/appliances", status_code=status.HTTP_201_CREATED)
def add_household_appliance(payload: ApplianceModel):
    app_id = payload.id or f"app-{int(datetime.now().timestamp() * 1000)}"
    doc = {
        "id": app_id,
        "customerId": payload.customer_id or "cust-default",
        "name": payload.name,
        "type": payload.type,
        "brandModel": payload.brand_model or "",
        "installedDate": payload.installed_date,
        "lastServiceDate": payload.last_service_date,
        "usageLevel": payload.usage_level or "moderate",
        "status": payload.status or "Good Condition",
        "healthScore": payload.health_score or 100,
        "aiRecommendation": payload.ai_recommendation or "Operating smoothly.",
        "createdAt": datetime.now().isoformat()
    }

    if db is not None:
        db.household_appliances.insert_one(doc)
        doc.pop("_id", None)
    else:
        MEMORY_DB["household_appliances"].append(doc)

    return {"success": True, "appliance": doc}

@app.delete("/api/v1/household/appliances/{appliance_id}")
def delete_household_appliance(appliance_id: str):
    if db is not None:
        res = db.household_appliances.delete_one({"id": appliance_id})
        if res.deleted_count == 0:
            raise HTTPException(status_code=404, detail="Appliance not found.")
    else:
        orig = len(MEMORY_DB["household_appliances"])
        MEMORY_DB["household_appliances"] = [a for a in MEMORY_DB["household_appliances"] if a["id"] != appliance_id]
        if len(MEMORY_DB["household_appliances"]) == orig:
            raise HTTPException(status_code=404, detail="Appliance not found.")

    return {"success": True, "message": "Appliance removed from Digital Twin."}

# ---------------------------------------------------------------------------
# 5. Dual Real-Time Notifications Endpoints
# ---------------------------------------------------------------------------

@app.get("/api/v1/notifications")
def get_notifications(target_role: Optional[str] = None, user_id: Optional[str] = None):
    query: Dict[str, Any] = {}
    if target_role:
        query["targetRole"] = target_role
    if user_id:
        query["$or"] = [{"targetUserId": user_id}, {"targetPhone": user_id}]

    if db is not None:
        notifs = list(db.notifications.find(query).sort("timestamp", -1))
        for n in notifs:
            n.pop("_id", None)
        return {"notifications": notifs}
    else:
        filtered = MEMORY_DB["notifications"]
        if target_role:
            filtered = [n for n in filtered if n.get("targetRole") == target_role]
        return {"notifications": list(reversed(filtered))}

@app.post("/api/v1/notifications", status_code=status.HTTP_201_CREATED)
def add_notification(payload: NotificationModel):
    notif_doc = {
        "id": f"notif-{int(datetime.now().timestamp() * 1000)}",
        "targetRole": payload.target_role,
        "targetUserId": payload.target_user_id,
        "targetPhone": payload.target_phone,
        "bookingId": payload.booking_id,
        "title": payload.title,
        "message": payload.message,
        "type": payload.type or "info",
        "action": payload.action or "bookings",
        "read": False,
        "timestamp": datetime.now().isoformat()
    }

    if db is not None:
        db.notifications.insert_one(notif_doc)
        notif_doc.pop("_id", None)
    else:
        MEMORY_DB["notifications"].append(notif_doc)

    return {"success": True, "notification": notif_doc}

# ---------------------------------------------------------------------------
# 6. Customer <-> Provider In-App Chat Endpoints
# ---------------------------------------------------------------------------

@app.get("/api/v1/chat/{request_id}")
def get_chat_history(request_id: str):
    if db is not None:
        msgs = list(db.chat_messages.find({"requestId": request_id}).sort("timestamp", 1))
        for m in msgs:
            m.pop("_id", None)
        return {"messages": msgs}
    else:
        filtered = [m for m in MEMORY_DB["chat_messages"] if m["requestId"] == request_id]
        return {"messages": filtered}

@app.post("/api/v1/chat/{request_id}", status_code=status.HTTP_201_CREATED)
def send_chat_message(request_id: str, payload: ChatMessageModel):
    new_msg = {
        "messageId": f"msg-{int(datetime.now().timestamp() * 1000)}",
        "requestId": request_id,
        "customerId": payload.customer_id,
        "providerId": payload.provider_id,
        "senderRole": payload.sender_role,
        "senderName": payload.sender_name,
        "message": payload.message,
        "timestamp": datetime.now().isoformat()
    }

    if db is not None:
        db.chat_messages.insert_one(new_msg)
        new_msg.pop("_id", None)
    else:
        MEMORY_DB["chat_messages"].append(new_msg)

    return {"success": True, "message": new_msg}

# ---------------------------------------------------------------------------
# 7. Static Frontend File Serving (Unified Full-Stack Deployment)
# ---------------------------------------------------------------------------
try:
    from fastapi.staticfiles import StaticFiles
    # Locate frontend root directory (parent of backend/ or current dir)
    base_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    if not os.path.exists(os.path.join(base_dir, "index.html")):
        base_dir = os.path.abspath(".")

    if os.path.exists(os.path.join(base_dir, "index.html")):
        app.mount("/", StaticFiles(directory=base_dir, html=True), name="frontend")
        print(f"[INFO] Mounted static frontend directory from: {base_dir}")
except Exception as e:
    print(f"[WARN] Could not mount static frontend: {e}")

