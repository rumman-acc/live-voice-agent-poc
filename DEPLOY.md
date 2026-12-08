# Deploy to Render (free) with a fixed username and password

1. Push this folder to a **private** GitHub repository (`.env` and `conversations/` are git-ignored).
2. Render > New > Blueprint > pick the repo (it reads `render.yaml`).
3. Set the secret values when prompted:
   - `AZURE_OPENAI_API_KEY`  your Foundry key
   - `APP_USERNAME` and `APP_PASSWORD`  the one login everybody uses. Pick a long password (16+ characters).
   `SESSION_SECRET` is generated for you.
4. Deploy, open the URL, sign in, allow the microphone.

## How sign-in works
- The page and the voice connection both require the login. Without it the app refuses to start on Render.
- After 5 wrong attempts from one address, that address is locked for a minute.
- To change the password, edit `APP_PASSWORD` in Render and redeploy. Everyone is signed out within 8 hours anyway.
- Microsoft Entra sign-in (@accelance.io accounts) is still in the code. It is used when `MS_TENANT_ID`, `MS_CLIENT_ID`,
  `MS_CLIENT_SECRET` and `PUBLIC_URL` are set and `APP_USERNAME` / `APP_PASSWORD` are not.

## Free tier behaviour
- The service sleeps after ~15 minutes idle; the first visit then takes about a minute to wake.
- The disk is not persistent: files in `conversations/` disappear on redeploy or restart.
