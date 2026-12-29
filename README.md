# Patient Check-in

A short, friendly chat that checks in on a patient once a day. It asks about mood, pain, sleep and symptoms. AI turns the replies into a record for the care team, and the patient confirms it.

> **Hackathon prototype. Not a medical device. It gives no medical advice and uses made-up data only.**

## Start it

You need Python 3.10 or newer and a free AI key.

1. Install what it uses. On Windows, type `python` if `python3` isn't found.
   ```
   python3 -m venv .venv
   source .venv/bin/activate        # Windows: .venv\Scripts\activate
   pip install -r requirements.txt
   ```
2. Get a free Gemini key at https://aistudio.google.com/apikey
3. Copy `.env.example` to a new file named `.env`, and paste the key after `AI_API_KEY=`.
4. Run `python app.py` and open http://localhost:8000

To answer by voice, press **Talk** and allow the microphone. This works in Chrome, Edge and Safari.

Press **How it works** to see how each reply was read, and to pick a made-up test patient.

## How it works

For each reply:

1. **Safety rule (code).** If the reply contains "chest pain", "can't breathe" or "fainted", the chat stops and shows a fixed message to call 911. This runs before the AI.
2. **AI reads the reply** and fills in a form: the value, and the exact words it relied on. It also flags emergencies said in other words, and requests for medical advice.
3. **Code checks the AI.** Did the patient really say those words? Did they say that number? Is it in range? If not, the chat asks again. Sleep given as times is worked out by code.
4. **The patient confirms** the summary, or fixes it.

The AI never writes anything the patient sees. Every sentence is fixed text in `questions.json`, `checkin/engine.py` or `checkin/safety.py`.

| File | What it does |
|---|---|
| `questions.json` | The questions. Add or change one here |
| `checkin/safety.py` | Emergency phrases and the fixed messages |
| `checkin/ai.py` | The AI step and its instructions |
| `checkin/checks.py` | The checks on the AI |
| `checkin/engine.py` | The conversation and the record |
| `app.py`, `static/` | The web server and the screens |
| `checkin/rules_only.py` | A version with no AI, used only for comparison in the scores |
| `evaluate.py`, `data/` | Scores the AI on 12 test patients, 16 extra replies and a blind set |
| `tests/` | Tests for the code around the AI, using a stand-in for the AI |

Finished check-ins are saved in `records/` on your own computer.

## Check how well it works

- `python evaluate.py` scores the real AI and takes about 8 minutes on the free limit. See the results at http://localhost:8000/results
- `python evaluate.py T7 X3` runs only those cases.
- `python -m pytest` tests the code without using AI.

## What doesn't work yet, and what is made up

- All patients and replies are made up.
- The record is saved as a file. It isn't sent to anyone, and nobody watches the chat.
- The phrase rule can't tell "no chest pain" from "chest pain", so it stops for both, on purpose.
- Emergencies said in other words depend on the AI, so some could be missed.
- Mood words become a number by the AI's judgment, so the patient confirms it.
- Talking uses the browser's own speech recognition, which may send the sound to the browser's maker. It can mishear, so the patient sees the words before sending them. For safety, the emergency rule also reads the browser's other guesses.
- English only.

## Tools used

Python, FastAPI, Uvicorn, HTTPX, python-dotenv and pytest. The AI model is Gemini, through its free tier. Claude helped write the code.

## Rules for this repo

- Made-up patients only. Never enter real health information, including your own.
- Keep API keys in `.env`, which Git ignores.
- Leave names, schools and employers out of the code and commit messages.
- Don't add an open-source licence.
