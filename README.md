# Game Vision

Real-time hand and body tracking in the browser, turned into four interactive webcam experiences. Built with MediaPipe Tasks Vision (HandLandmarker, PoseLandmarker) and served by a small Flask blueprint.

## Modes

- **Hand Defender** – arcade shooter. One hand aims and moves, a pinch with the other hand fires, a fist raises a shield.
- **Air Synth** – hand position over screen zones plus a pinch plays notes, chords and drums (six instruments). A looper records and layers phrases; reverb and delay follow the distance between your hands. "AI Jam" sends the last recorded pattern to an LLM and layers back a complementary phrase.
- **Air Paint** – pinch to draw, hold your palm over the colour strip to pick a colour, make a fist to clear.
- **Body Dodge** – full-body mode: the centre of your torso dodges hazards and collects pickups.

## How it works

- Landmark detection runs **in the browser** (MediaPipe WASM), so video frames never leave the user's machine.
- All four modes share one camera and tracking layer; gestures (pinch, fist, open palm) are derived from hand landmarks.
- The server side is one Flask blueprint: `GET /vision` serves the page, `POST /vision/api/jam` makes a single stateless LLM call for AI Jam.
- Designed to mount into a larger app with one line (`mount_vision(app, router)`) without touching the host app.

## Run

```bash
pip install -r requirements.txt
python run.py
# open http://127.0.0.1:5000/vision and allow camera access
```

Without an LLM router the AI Jam button is disabled; the four modes work.

## Stack

Python, Flask, JavaScript, MediaPipe Tasks Vision, Tone.js, Canvas.

## Author

Ali Farashah – [LinkedIn](https://www.linkedin.com/in/ali-hosseini-farashah-6988a313a) · [GitHub](https://github.com/alifarashah67)
