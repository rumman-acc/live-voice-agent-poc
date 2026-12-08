# Deploy to Render (free) with @accelance.io-only sign-in

## 1. Microsoft Entra app registration (one time, ~5 min)
Azure portal > Microsoft Entra ID > App registrations > New registration
- Name: COW Voice Agent
- Supported account types: **Accounts in this organizational directory only** (single tenant)
- Redirect URI (type **Web**): `https://<your-render-url>/auth/callback`
  (the URL is `https://cow-voice-agent.onrender.com` unless Render adds a suffix; edit later if needed)
Then: Certificates & secrets > New client secret > copy the **Value**.
From the Overview page copy **Application (client) ID** and **Directory (tenant) ID**.

## 2. Render
1. Push this folder to a **private** GitHub repository (`.env` and `conversations/` are git-ignored).
2. Render > New > Blueprint > pick the repo (it reads `render.yaml`).
3. Set the secret values when prompted:
   - `AZURE_OPENAI_API_KEY`  (your Foundry key)
   - `MS_TENANT_ID`, `MS_CLIENT_ID`, `MS_CLIENT_SECRET`  (from step 1)
   - `PUBLIC_URL`  e.g. `https://cow-voice-agent.onrender.com`
   `SESSION_SECRET` is generated for you.
4. Deploy, open the URL, sign in with your @accelance.io account, allow the microphone.

## Behaviour of the free tier
- The service sleeps after ~15 minutes idle; the first visit then takes about a minute to wake.
- The disk is not persistent: files in `conversations/` disappear on redeploy or restart.
- Only one service instance; fine for a POC and demos.
