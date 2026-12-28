# MediTrack AI — Frontend

Smart Medicine Information and Medication Reminder System (React + Vite + Tailwind CSS v4).

## Architecture

- **Authentication:** Supabase Auth (`@supabase/supabase-js`, PKCE flow) — email/password registration, login, logout, email verification, password recovery, session persistence.
- **Application Database:** MongoDB Atlas (accessed **only** through the Python + FastAPI backend, never from the browser).
- **API Client:** Axios (`src/services/httpClient.js`) automatically attaches the Supabase access token as `Authorization: Bearer <token>` on requests to FastAPI.
- **AI / RAG (Backend):** Planned Groq Cloud API + Hugging Face embeddings + FAISS vector search exposed via `/api/v1/assistant/chat`.

## Running Locally

```bash
cd frontend
npm install
npm run dev
```

Open `http://localhost:5173`.

## Environment Configuration

Copy `frontend/.env.example` to `frontend/.env.local`:

```env
VITE_SUPABASE_URL=https://YOUR_PROJECT_ID.supabase.co
VITE_SUPABASE_PUBLISHABLE_KEY=YOUR_PUBLISHABLE_KEY
VITE_API_BASE_URL=http://localhost:8000
VITE_DEMO_MODE=false
```

Legacy projects may use `VITE_SUPABASE_ANON_KEY` instead of `VITE_SUPABASE_PUBLISHABLE_KEY`.

**Security rule:** Never place Supabase `service_role`/secret keys, MongoDB URIs, Groq API keys, Hugging Face tokens, or any private credentials in frontend code or `VITE_*` variables.

## Modes

- **Unconfigured (default without `.env.local`):** Protected routes redirect to `/login`, which renders a Setup Required screen listing missing env vars. No fake authentication is allowed. You may explicitly click **Open Isolated Demo Preview** to explore the UI with sample data.
- **Demo Preview (`VITE_DEMO_MODE=true` or button on Setup screen):** Completely separated local sample data persisted in `localStorage` (`meditrack_demo_*`). Displays a persistent Demo Preview banner.
- **Live Mode (`VITE_SUPABASE_URL` + key configured):** Uses real Supabase Auth. Does **not** mix sample data into real user accounts.

## Supabase Dashboard Redirect URLs

Add these under **Authentication → URL Configuration**:

- Site URL: `http://localhost:5173`
- Redirect URLs:
  - `http://localhost:5173/auth/callback`
  - `http://localhost:5173/reset-password`

## Connected FastAPI Endpoints

- `GET /auth/me` · `GET/PUT /users/profile` · `GET/POST/PUT/DELETE /family-profiles`
- `GET /prescriptions` · `POST /prescriptions/upload` · `GET /prescriptions/{id}/document` · `POST /prescriptions/{id}/process` · `PUT /prescriptions/{id}/review` · `POST /prescriptions/{id}/confirm` · `DELETE /prescriptions/{id}`
- `GET/POST /medicines` · `GET/PUT/DELETE /medicines/{id}` · `PATCH /medicines/{id}/stock` · `PATCH /medicines/{id}/status` · `GET /medicines/stock/low` · `GET /medicines/expiring`
- `GET/POST /reminders` · `GET /reminders/today` · `GET /reminders/upcoming` · `GET/PUT/DELETE /reminders/{id}` · `PATCH /reminders/{id}/status`
- `GET/POST /medication-logs` · `GET /medication-logs/missed` · `PUT /medication-logs/{id}`
- `GET /notifications` · `GET /notifications/unread-count` · `POST /notifications/generate-due` · `PATCH /notifications/{id}/read`
- `GET /adherence/summary` · `GET /adherence/weekly` · `GET /adherence/medicine/{id}`
- `POST /assistant/chat` · `GET/DELETE /assistant/history` · `GET /assistant/history/{id}` · `POST /assistant/feedback`

FastAPI must verify every Supabase Bearer JWT (JWKS public keys recommended at `https://<project-ref>.supabase.co/auth/v1/.well-known/jwks.json`), derive `user_id` from the verified `sub` claim, and scope every MongoDB Atlas query by `{ user_id }`.

## Build

```bash
cd frontend
npm run build
```
