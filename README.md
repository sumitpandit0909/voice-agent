# Voice Calling Agent

This is a minimal voice calling agent using FastAPI, Twilio, Sarvam AI, and OpenRouter.

## Setup

1.  **Install Dependencies**:
    ```bash
    pip install -r requirements.txt
    ```

2.  **Configure Environment**:
    - Build `.env` file with your API keys.
    ```env
    TWILIO_ACCOUNT_SID=...
    TWILIO_AUTH_TOKEN=...
    SARVAM_API_KEY=...
    OPENROUTER_API_KEY=...
    BASE_URL=https://your-ngrok-url.ngrok-free.app
    ```

3.  **Run with Ngrok**:
    - Expose port 8000:
    ```bash
    ngrok http 8000
    ```
    - Copy the `https` URL from ngrok to `BASE_URL` in `.env`.

## Running the Server

```bash
uvicorn main:app --reload
```

## Connecting to Twilio (Detailed Guide)

### 1. Get Credentials
1.  Log in to your [Twilio Console](https://console.twilio.com/).
2.  Copy your **Account SID** and **Auth Token** from the dashboard.
3.  Paste them into your `.env` file:
    ```env
    TWILIO_ACCOUNT_SID=AC...
    TWILIO_AUTH_TOKEN=...
    ```

### 2. Get a Phone Number
1.  Go to **Phone Numbers** > **Manage** > **Buy a number** (or use an existing one).
2.  Make sure the number supports **Voice**.
3.  Add this number to your `.env` file as `TWILIO_PHONE_NUMBER` (e.g., `+1234567890`).

### 3. Configure the Webhook
This tells Twilio where to send the audio when a call starts.

1.  Go to **Phone Numbers** > **Manage** > **Active numbers**.
2.  Click on your phone number.
3.  Scroll down to the **Voice & Fax** section.
4.  **A CALL COMES IN**:
    - Select **Webhook**.
    - **URL**: Enter your ngrok URL + `/voice`.
      - Example: `https://your-ngrok-url.ngrok-free.app/voice`
    - **HTTP Method**: Select `POST`.
5.  **Click Save**.

### 4. For Outbound Calls (Important!)
If you are on a **Twilio Free Trial**:
1.  You can only call **Verified Caller IDs**.
2.  Go to **Phone Numbers** > **Manage** > **Verified Caller IDs**.
3.  Add and verify the real phone number you want to call (your personal mobile).
4.  You cannot call unverified numbers until you upgrade your account.

### 5. Running the System
1.  Run `ngrok http 8000` (if not running).
2.  Copy the `https` URL to `BASE_URL` in `.env`.
3.  Run the Python server:
    ```bash
    uvicorn main:app --reload
    ```
4.  **Test Outbound Call**:
    - Open a new terminal.
    - Run the following command (replace with your personal number):
    ```bash
    curl -X POST "http://localhost:8000/make-call" -d "to_number=+15551234567"
    # Note: On Windows PowerShell use:
    # Invoke-WebRequest -Uri "http://localhost:8000/make-call" -Method Post -Body @{to_number="+15551234567"}
    ```
5.  **Test Inbound Call**:
    - Call your Twilio number from your phone.

