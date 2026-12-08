"""End-to-end voice test: synthesizes caller speech (accents, slow rates, long pauses) with Azure TTS,
streams it to the running server's /ws in real time, and reports what the agent did.

Usage: python e2e_voice_test.py [scenario ...]    (server must be running on :8000)
"""
import asyncio
import base64
import json
import os
import re
import sys
import time
import urllib.request
from pathlib import Path

import websockets
from dotenv import load_dotenv

BASE = Path(__file__).parent
load_dotenv(BASE / ".env")
KEY = os.environ["AZURE_OPENAI_API_KEY"]
TTS_URL = os.environ["AZURE_VOICELIVE_ENDPOINT"].rstrip("/") + "/tts/cognitiveservices/v1"
SR = 24000


def tts(text: str, voice: str, rate: str = "0%") -> bytes:
    lang = "-".join(voice.split("-")[:2])
    ssml = (f"<speak version='1.0' xml:lang='{lang}'><voice name='{voice}'>"
            f"<prosody rate='{rate}'>{text}</prosody></voice></speak>")
    req = urllib.request.Request(TTS_URL, data=ssml.encode(), headers={
        "Ocp-Apim-Subscription-Key": KEY, "Content-Type": "application/ssml+xml",
        "X-Microsoft-OutputFormat": "raw-24khz-16bit-mono-pcm"})
    return urllib.request.urlopen(req, timeout=30).read()


# Each step: (spoken text, seconds of silence after it, expect_reply)
# expect_reply=True  -> the caller finished a turn; wait for the agent to answer.
# expect_reply=False -> caller is mid-dictation; the agent must stay quiet through the pause.
MUST = {"us-normal": ["payment approved"], "india-slow": ["payment approved"], "uk-chatty": ["payment approved"],
        "partial-then-reread": ["payment approved"], "au-decline-x2": ["(not|n't) approved", "three-one-one agent"]}
SCENARIOS = {
    # The field bug: only 12 digits captured, agent prompts, caller re-reads the WHOLE number.
    "partial-then-reread": dict(voice="en-US-JennyNeural", rate="0%", steps=[
        ("Yes, go ahead.", 0, True),
        ("4 5 6 7", 1.0, False), ("8 9 1 2", 1.0, False), ("3 4 5 6", 0, True),
        ("4 5 6 7 8 9 1 2 3 4 5 6 7 8 9 1", 0, True),
        ("September twenty twenty eight", 0, True),
        ("4 4 4", 0, True)]),
    "us-normal": dict(voice="en-US-GuyNeural", rate="0%", steps=[
        ("Yes, go ahead.", 0, True),
        ("4 1 1 1", 1.2, False), ("1 1 1 1", 1.2, False), ("1 1 1 1", 1.2, False), ("1 1 1 1", 0, True),
        ("June twenty twenty eight", 0, True),
        ("1 2 3", 0, True),
        ("Thursday morning please", 0, True)]),
    "india-slow": dict(voice="en-IN-NeerjaNeural", rate="-30%", steps=[
        ("Yes please, go ahead.", 0, True),
        ("four one one one", 3.0, False), ("one one one one", 3.0, False),
        ("one one one one", 3.5, False), ("one one one one", 0, True),
        ("zero six, twenty eight", 0, True),
        ("one, two, three", 0, True),
        ("Thursday morning", 0, True)]),
    "uk-chatty": dict(voice="en-GB-RyanNeural", rate="-10%", steps=[
        ("Yes, one moment, let me find my card.", 0, True),
        ("Okay, I have it, go ahead.", 0, True),
        ("Right.", 1.0, False), ("5 1 5 1", 2.5, False), ("6 2 6 2", 2.5, False),
        ("Sorry, can you hear me alright?", 0, True),
        ("7 3 7 3", 2.0, False), ("4 4 4 4", 0, True),
        ("August twenty twenty seven", 0, True),
        ("7 8 9", 0, True)]),
    "au-decline-x2": dict(voice="en-AU-WilliamNeural", rate="0%", steps=[
        ("Yes, go ahead.", 0, True),
        ("4 5 6 7", 1.5, False), ("8 9 1 2", 1.5, False), ("3 4 5 6", 1.5, False), ("0 0 0 2", 0, True),
        ("July twenty twenty nine", 0, True), ("4 5 6", 0, True),
        ("Yes, try another card.", 0, True),
        ("4 0 2 8", 1.5, False), ("1 7 3 9", 1.5, False), ("5 6 4 8", 1.5, False), ("0 0 0 2", 0, True),
        ("August twenty twenty seven", 0, True), ("7 8 9", 0, True)]),
}


class Run:
    def __init__(self, ws):
        self.ws, self.t0 = ws, time.time()
        self.active = False
        self.events = []          # (t, kind, text)
        self.reply_count = 0
        self.last_done = 0.0
        self.violations = []

    def now(self):
        return round(time.time() - self.t0, 1)

    async def reader(self):
        async for raw in self.ws:
            ev = json.loads(raw)
            t = ev["type"]
            if t == "response.created":
                self.active = True
            elif t == "response.done":
                self.active = False
                self.reply_count += 1
                self.last_done = time.time()
            elif t == "response.audio_transcript.done":
                self.events.append((self.now(), "AGENT", ev["transcript"]))
            elif t == "conversation.item.input_audio_transcription.completed":
                self.events.append((self.now(), "HEARD", ev["transcript"]))
            elif t == "input_audio_buffer.speech_started" and self.active:
                self.events.append((self.now(), "-", "(agent interrupted by caller)"))
            elif t == "error":
                self.events.append((self.now(), "ERROR", ev.get("error", {}).get("message", str(ev))))

    async def stream(self, pcm: bytes, pause: float):
        pcm += b"\x00\x00" * int(SR * pause)
        step = int(SR * 0.1) * 2
        for i in range(0, len(pcm), step):
            await self.ws.send(json.dumps({"type": "input_audio_buffer.append",
                                           "audio": base64.b64encode(pcm[i:i + step]).decode()}))
            await asyncio.sleep(0.1)

    async def wait_agent_done(self, started_replies: int, timeout=25):
        end = time.time() + timeout
        while time.time() < end:
            if self.reply_count > started_replies and not self.active:
                await self.stream(b"", 0.4)
                if not self.active:
                    return True
            await self.stream(b"", 0.1)   # a real mic keeps sending silence while we wait
        return False


async def run(name):
    sc = SCENARIOS[name]
    print(f"\n######## {name}  ({sc['voice']}, rate {sc['rate']})")
    audio = {text: tts(text, sc["voice"], sc["rate"]) for text, _, _ in sc["steps"]}  # no synth gaps mid-call
    async with websockets.connect("ws://localhost:8000/ws", max_size=None) as ws:
        r = Run(ws)
        reader = asyncio.create_task(r.reader())
        await r.wait_agent_done(0, 25)  # greeting
        for text, pause, expect in sc["steps"]:
            before = r.reply_count
            r.events.append((r.now(), "SAYS", text))
            await r.stream(audio[text], pause if not expect else 0.3)
            if expect:
                if not await r.wait_agent_done(before):
                    r.violations.append(f"no agent reply after: {text!r}")
            else:
                if r.reply_count > before or r.active:
                    r.violations.append(f"agent spoke during dictation pause after {text!r}")
        reader.cancel()
        said = " ".join(x for _, k, x in r.events if k == "AGENT").lower().replace("’", "'")
        for phrase in MUST.get(name, []):
            if not re.search(phrase, said):
                r.violations.append(f"agent never said {phrase!r}")
        for t, k, x in r.events:
            print(f"{t:6.1f}s {k:6} {x}")
        early = [x for _, k, x in r.events if k == "AGENT" and re.search(r"(not|n't) approved", x.lower().replace("’", "'"))]
        if name == "au-decline-x2" and len(early) < 2:
            r.violations.append("expected two decline messages")
        print("RESULT:", "PASS" if not r.violations else "ISSUES -> " + "; ".join(r.violations))
        return not r.violations


async def main():
    names = sys.argv[1:] or list(SCENARIOS)
    ok = [await run(n) for n in names]
    print("\nSUMMARY:", dict(zip(names, ok)))


asyncio.run(main())
