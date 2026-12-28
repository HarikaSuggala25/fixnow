# FixNow — Project Work Summary

**Repository:** `https://github.com/HarikaSuggala25/fixnow` (branch: `main`)  
**Live Deployment (Render):** `https://fixnow-1-o58b.onrender.com`  
**Stack:** HTML5, CSS3, Vanilla JavaScript, Leaflet/OpenStreetMap, Web Speech API, Python FastAPI, Uvicorn, PyMongo / MongoDB

---

## 1. Frontend Pages Built

| File | Purpose |
| :--- | :--- |
| `index.html` | Landing page, hero section, service categories, and workflow overview |
| `auth.html` | Customer & Service Provider registration and login with 6-rule password validation and interactive voice guidance |
| `services.html` | Service discovery, category filters, Leaflet map, and GPS proximity search |
| `provider.html` | Public provider profile, custom rate card display, customer reviews, and booking flow |
| `provider-dashboard.html` | Provider dashboard for incoming/upcoming bookings, custom rate card management, availability status, working hours/travel radius (1–50 km), and `[📍 Detect Workshop GPS]` |
| `household.html` | Household Digital Twin for tracking home appliances, Household Health Score, and preventive maintenance alerts |
| `voice.html` | Multilingual AI Voice Assistant interface |
| `csp_survey/` (`index.html`, `script.js`, `style.css`) | Community Service Project survey module |
| `css/style.css` | Master responsive stylesheet and design system |

---

## 2. Client-Side JavaScript Modules (`js/`)

| File | Responsibilities Implemented |
| :--- | :--- |
| `js/api.js` | REST API bridge (`window.FixNowAPI`) syncing auth, providers, bookings, rate cards, and appliances with FastAPI/MongoDB, with transparent `localStorage` fallback |
| `js/auth.js` | Customer & Provider authentication, session management, zero default/dummy logins, and strict 6-rule password validation |
| `js/authVoice.js` | Context-aware, field-by-field voice onboarding guide on `auth.html` in English, Telugu, Hindi, and Tamil |
| `js/voice.js` | Multilingual AI Voice Assistant (English, Telugu, Hindi, Tamil): technician discovery, voice booking workflow, booking status checks, provider-only request handling with security boundaries, Digital Twin queries, login/registration/password guidance (Intents 10A–10F), and customer/provider location-change guidance (Intent 10G) |
| `js/main.js` | Global header navigation, auth state rendering, notifications bell, toasts, GPS coordinate helper, booking modal, and Customer Profile modal with `[📍 Use Current GPS]` reverse geocoding via OpenStreetMap Nominatim |
| `js/services.js` | Geospatial search, category filtering, distance calculation, and Leaflet map integration |
| `js/providerDashboard.js` | Request status lifecycle (`Pending` → `Accepted` / `Rejected` / `Completed`), manual custom rate card CRUD (no default prices/services), availability toggles, working hours/radius updates, and workshop GPS detection |
| `js/household.js` | Household Digital Twin state, appliance addition/removal, health score computation, and maintenance recommendations |
| `js/chat.js` | Customer ↔ Provider in-app messaging per booking |
| `js/notifications.js` | Bidirectional notification center and unread badge counter |
| `js/mockData.js` | Data structures, category mappings, and keyword/intent definitions |

---

## 3. Backend Microservice & Database (`backend/`)

Implemented in `backend/main.py` (FastAPI `2.5.0` + PyMongo for MongoDB `fixnow_db`, with a high-availability in-memory fallback store if MongoDB is offline) and mounted with static frontend serving at `/`.

### MongoDB Indexes Configured (`backend/main.py`)
- `users`: unique sparse indexes on `email` and `mobile`, plus `2dsphere` index on GeoJSON `location`
- `bookings`: unique index on `requestId`, indexes on `customerId` and `providerId`
- `household_appliances`: unique index on `id`
- `notifications`: unique index on `id`
- `chat_messages`: index on `requestId`

### REST API Endpoints Implemented
- **System & Frontend:**
  - `GET /` — Serves `index.html` (static frontend mounted across root)
  - `GET /api/v1/health` — Backend and database status check
  - `GET /docs` — Interactive Swagger UI
- **Authentication:**
  - `POST /api/v1/auth/customer/register`
  - `POST /api/v1/auth/provider/register`
  - `POST /api/v1/auth/login`
- **Providers & Rate Cards:**
  - `GET /api/v1/providers/nearby`
  - `PUT /api/v1/providers/{provider_id}/rate-card`
- **Bookings Lifecycle:**
  - `POST /api/v1/bookings`
  - `GET /api/v1/bookings`
  - `PATCH /api/v1/bookings/{request_id}/status`
- **Household Digital Twin:**
  - `GET /api/v1/household/appliances`
  - `POST /api/v1/household/appliances`
  - `DELETE /api/v1/household/appliances/{appliance_id}`
- **Notifications & Chat:**
  - `GET /api/v1/notifications` / `POST /api/v1/notifications`
  - `GET /api/v1/chat/{request_id}` / `POST /api/v1/chat/{request_id}`

---

## 4. Key Features & Rules Implemented

1. **Zero Default / Dummy Logins or Rate Cards:**
   - Removed default credentials and pre-populated mock service prices; providers manually configure their own rate cards and services.
2. **Multilingual Voice Guidance & Onboarding:**
   - Voice assistant covers English, Telugu, Hindi, and Tamil for service discovery, booking confirmation, role-restricted provider actions, account creation, login steps, password rules, and navigation.
3. **Flexible Location Updating for Both Roles:**
   - **Customers:** Update address/GPS from the Customer Profile modal (`[📍 Use Current GPS]`), search any location on `services.html`, or specify a doorstep address per booking.
   - **Providers:** Update workshop GPS via `[📍 Detect Workshop GPS]` in `provider-dashboard.html` ("My Profile") and adjust service travel radius (1–50 km) in "Availability & Working Hours".
   - Both flows are explained interactively via Voice Assistant Intent 10G.

---

## 5. Automated Testing & Verification

| Test / Script | Scope & Verified Result |
| :--- | :--- |
| `test_voice_assistant.js` | **34 passed, 0 failed** across 13 scenarios (category lookup, Haversine nearest selection, voice booking lifecycle, booking status, provider actions, security boundary, Telugu/Hindi multilingual handling, Digital Twin query, honest empty state, login/signup instructions, location-change guidance) |
| `test_auth_voice.js` | **6 passed, 0 failed** (customer signup guide, provider signup & rate card guide, customer/provider login guides, 6-rule password policy, voice navigation) |
| `test_backend_mongo.py` | Verified FastAPI + MongoDB schema/endpoint logic (health, customer & provider registration with GeoJSON Point, nearby discovery, booking creation/acceptance, Digital Twin add/get) in in-memory resilient fallback mode |
| `verify_all.py` & `verify_links.py` | Project integrity and internal link validation scripts |

---

## 6. Documentation & Deployment History

### Documentation Files
- `README.md` — Project overview and local setup guide
- `ARCHITECTURE.md` — System architecture and component flows
- `MODELS_AND_FRAMEWORKS.md` — Stack and framework breakdown
- `PROJECT_TECHNICAL_MANUAL.md` — Full engineering and technical manual
- `VIVA_QUESTIONS.md` — Project Q&A / viva preparation reference
- `backend/README.md` — Backend microservice documentation

### GitHub Commits (`main`)
1. `5f0a654` — Initial FixNow project push (40 files)
2. `db4d009` — Added `package.json`, `server.js`, and `requirements.txt` for cloud deployment
3. `0d6a30f` — Added `Procfile`, `gunicorn` dependency, and mounted static frontend inside `backend/main.py`
4. `26b9aa9` — Updated `run_backend.py` `$PORT` launcher and added `aiofiles` & `email-validator` to `requirements.txt`
5. `dfe954b` — Served `index.html` at `/` and moved backend status to `/api/v1/health`

### Deployment Configuration Files
- `Procfile` (`web: python run_backend.py`)
- `run_backend.py` / `run_backend.bat`
- `requirements.txt` / `backend/requirements.txt`
- `backend/.env.example`
- `package.json` / `server.js`

---

## 7. Known Pending Improvement (Optional)
- In `js/api.js` (lines 10 and 16), API calls currently target `http://localhost:8000`. Updating `API_BASE` to use `window.location.origin` (or a relative `/api/v1` path) and configuring `MONGODB_URI` in Render's environment variables will enable live MongoDB Atlas persistence directly from the hosted Render URL.
