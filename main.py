import os
import json
import base64
import asyncio
import audioop
import uvicorn
import httpx
from fastapi import FastAPI, WebSocket, Request, WebSocketDisconnect
from fastapi.responses import HTMLResponse, Response
from fastapi import Form
from twilio.rest import Client
from dotenv import load_dotenv

load_dotenv()

# Configuration
TWILIO_ACCOUNT_SID = os.getenv("TWILIO_ACCOUNT_SID")
TWILIO_AUTH_TOKEN = os.getenv("TWILIO_AUTH_TOKEN")
TWILIO_PHONE_NUMBER = os.getenv("TWILIO_PHONE_NUMBER")
SARVAM_API_KEY = os.getenv("SARVAM_API_KEY")
OPENROUTER_API_KEY = os.getenv("OPENROUTER_API_KEY")
BASE_URL = os.getenv("BASE_URL")

# Twilio Client
twilio_client = Client(TWILIO_ACCOUNT_SID, TWILIO_AUTH_TOKEN)

# Audio Configuration
CHUNK_SIZE = 160  # Size of audio chunks (20ms)
SAMPLE_RATE = 8000
CHANNELS = 1

app = FastAPI()

@app.on_event("startup")
async def startup_event():
    print("Server started. Listening...")

@app.post("/make-call")
async def make_call(to_number: str = Form(...)):
    """Initiates an outbound call."""
    if not BASE_URL:
        return {"error": "BASE_URL not set"}
    
    # Clean up URL
    voice_url = BASE_URL
    if not voice_url.startswith("http"):
         voice_url = "https://" + voice_url
    if voice_url.endswith("/"):
        voice_url = voice_url[:-1]
    
    voice_url = f"{voice_url}/voice"

    print(f"Initiating call to {to_number} with webhook {voice_url}")

    try:
        call = twilio_client.calls.create(
            to=to_number,
            from_=TWILIO_PHONE_NUMBER,
            url=voice_url,
            method="POST"
        )
        return {"message": "Call initiated", "call_sid": call.sid}
    except Exception as e:
        return {"error": str(e)}

@app.post("/voice")
async def voice(request: Request):
    """Reflects the TwiML to connect the call to the WebSocket."""
    # We need the host to build the WebSocket URL
    # If BASE_URL is set in .env, use it (specifically for ngrok)
    host = request.headers.get("host")
    if BASE_URL:
        # standardizing to "ws://domain" or "wss://domain"
        # If BASE_URL includes https://, replace with wss://
        ws_url = BASE_URL.replace("https://", "wss://").replace("http://", "ws://") + "/ws"
    else:
        ws_url = f"wss://{host}/ws"
    
    twiml_response = f"""<?xml version="1.0" encoding="UTF-8"?>
<Response>
    <Connect>
        <Stream url="{ws_url}" />
    </Connect>
</Response>
"""
    return Response(content=twiml_response, media_type="application/xml")

@app.websocket("/ws")
async def websocket_endpoint(websocket: WebSocket):
    await websocket.accept()
    print("WebSocket connection accepted.")

    # Audio buffer for incoming audio
    audio_buffer = bytearray()
    
    # Simple silence detection parameters
    # This is a very basic VAD implementation
    SILENCE_THRESHOLD = 500 # Amplitude threshold
    SILENCE_DURATION = 1.0 # Seconds of silence to trigger processing
    silence_chunks = 0
    required_silence_chunks = int(SILENCE_DURATION * (SAMPLE_RATE / CHUNK_SIZE))
    
    # State
    is_speaking = False
    stream_sid = None
    
    try:
        while True:
            data = await websocket.receive_text()
            event = json.loads(data)

            if event["event"] == "start":
                stream_sid = event["start"]["streamSid"]
                print(f"Stream started: {stream_sid}")
                # Send welcome message
                asyncio.create_task(send_welcome_message(websocket, stream_sid))

            elif event["event"] == "media":
                payload = event["media"]["payload"]
                chunk = base64.b64decode(payload)
                
                # Convert mulaw to PCM for processing/VAD
                try:
                    pcm_chunk = audioop.ulaw2lin(chunk, 2)
                except Exception as e:
                    # sometimes header issues or empty chunks
                    continue
                
                # Check volume (RMS)
                rms = audioop.rms(pcm_chunk, 2)
                
                if rms > SILENCE_THRESHOLD:
                    is_speaking = True
                    silence_chunks = 0
                    audio_buffer.extend(chunk) 
                else:
                    if is_speaking:
                        silence_chunks += 1
                        audio_buffer.extend(chunk)
                        
                        if silence_chunks > required_silence_chunks:
                            # Silence detected after speech, process the buffer
                            print("Silence detected, processing audio...")
                            if stream_sid:
                                await process_audio(websocket, audio_buffer, stream_sid)
                            
                            # Reset
                            audio_buffer = bytearray()
                            is_speaking = False
                            silence_chunks = 0
            

    except WebSocketDisconnect:
        print("WebSocket disconnected")
    except Exception as e:
        print(f"Error: {e}")

async def send_welcome_message(websocket: WebSocket, stream_sid: str):
    welcome_text = "Namaste! I am calling from Ayurveda Care. I am here to tell you about our new Blood Pressure management product. How are you doing today?"
    print(f"Sending welcome message: {welcome_text}")
    audio_content = await sarvam_tts(welcome_text)
    if audio_content:
        await send_audio_to_twilio(websocket, audio_content, stream_sid)

async def process_audio(websocket: WebSocket, audio_data: bytearray, stream_sid: str):
    """
    1. Convert audio_data (mulaw) to WAV.
    2. Send to Sarvam AI for STT.
    3. Send transcript to OpenRouter LLM.
    4. Send response to Sarvam AI TTS.
    5. Stream audio back to Twilio.
    """
    if not audio_data:
        return

    # 1. Convert mulaw -> WAV (PCM)
    pcm_data = audioop.ulaw2lin(audio_data, 2)
    
    import io
    import wave
    
    wav_buffer = io.BytesIO()
    with wave.open(wav_buffer, 'wb') as wav_file:
        wav_file.setnchannels(CHANNELS)
        wav_file.setsampwidth(2) # 16-bit PCM
        wav_file.setframerate(SAMPLE_RATE)
        wav_file.writeframes(pcm_data)
    
    wav_buffer.seek(0)
    
    # 2. Sarvam AI STT
    transcript = await sarvam_stt(wav_buffer)
    print(f"User Transcribed: {transcript}")
    
    if not transcript:
        return

    # 3. OpenRouter LLM
    llm_response = await openrouter_llm(transcript)
    print(f"LLM Response: {llm_response}")

    # 4. Sarvam AI TTS
    audio_content = await sarvam_tts(llm_response)
    
    if audio_content:
        # 5. Send back to Twilio
        await send_audio_to_twilio(websocket, audio_content, stream_sid)

async def sarvam_stt(audio_file):
    url = "https://api.sarvam.ai/speech-to-text-translate" # Corrected endpoint for Sarvam? Checking...
    # Actually most reliable is standard speech-to-text. Let's stick to what we had but verify endpoint if possible.
    # The common one is https://api.sarvam.ai/speech-to-text
    url = "https://api.sarvam.ai/speech-to-text"
    headers = {"api-subscription-key": SARVAM_API_KEY}
    
    files = {'file': ('audio.wav', audio_file, 'audio/wav')}
    data = {'model': 'saarika:v2.5'} 
    
    try:
        async with httpx.AsyncClient() as client:
            response = await client.post(url, headers=headers, files=files, data=data)
            if response.status_code == 200:
                result = response.json()
                return result.get("transcript", "")
            else:
                print(f"Sarvam STT Error: {response.text}")
                return None
    except Exception as e:
        print(f"Error calling Sarvam STT: {e}")
        return None

async def openrouter_llm(text):
    url = "https://openrouter.ai/api/v1/chat/completions"
    headers = {
        "Authorization": f"Bearer {OPENROUTER_API_KEY}",
        "Content-Type": "application/json"
    }
    system_prompt = """
    You are a friendly and persuasive sales agent for an Ayurvedic company.
    Your goal is to sell a natural product for high Blood Pressure (BP).
    - Start by asking how they are.
    - Explain the benefits of natural remedies (no side effects, long-term relief).
    - Be polite but persistent.
    - Keep responses short (under 2 sentences) for a natural voice conversation.
    - If the user is not interested, try to address their concern once, then politely sign off.
    """
    data = {
        "model": "openai/gpt-4o-mini", 
        "messages": [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": text}
        ]
    }
    
    try:
        async with httpx.AsyncClient() as client:
            response = await client.post(url, headers=headers, json=data)
            if response.status_code == 200:
                result = response.json()
                return result['choices'][0]['message']['content']
            else:
                print(f"OpenRouter Error: {response.text}")
                return "I'm sorry, I didn't catch that."
    except Exception as e:
        print(f"Error calling OpenRouter: {e}")
        return None

async def sarvam_tts(text):
    url = "https://api.sarvam.ai/text-to-speech"
    headers = {
        "api-subscription-key": SARVAM_API_KEY,
        "Content-Type": "application/json"
    }
    data = {
        "inputs": [text],
        "target_language_code": "hi-IN", 
        "speaker": "anushka", 
        "pitch": 0,
        "pace": 1.0,
        "loudness": 1.5,
        "speech_sample_rate": 8000, 
        "enable_preprocessing": True,
        "model": "bulbul:v2"
    }
    
    try:
        async with httpx.AsyncClient() as client:
            response = await client.post(url, headers=headers, json=data)
            if response.status_code == 200:
                result = response.json()
                if "audios" in result and len(result["audios"]) > 0:
                     return base64.b64decode(result["audios"][0])
                else:
                    return None
            else:
                print(f"Sarvam TTS Error: {response.text}")
                return None
    except Exception as e:
        print(f"Error calling Sarvam TTS: {e}")
        return None

async def send_audio_to_twilio(websocket: WebSocket, audio_data: bytes, stream_sid: str):
    import io
    import wave
    
    try:
        # Check if it has a WAV header
        with wave.open(io.BytesIO(audio_data), 'rb') as wav_file:
             raw_pcm = wav_file.readframes(wav_file.getnframes())
    except Exception:
        # If not WAV, assume raw PCM or just fail gracefully
         raw_pcm = audio_data

    # Convert to mulaw
    try:
        mulaw_data = audioop.lin2ulaw(raw_pcm, 2)
    except Exception as e:
        print(f"Error converting audio to mulaw: {e}")
        return

    payload = base64.b64encode(mulaw_data).decode("utf-8")
    
    msg = {
        "event": "media",
        "streamSid": stream_sid,
        "media": {
            "payload": payload
        }
    }
    
    await websocket.send_json(msg)

if __name__ == "__main__":
    uvicorn.run(app, host="0.0.0.0", port=8000)
