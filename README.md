# Patient Check-in

A short, friendly chat that checks in on a patient once a day. It asks about mood, pain, sleep and symptoms, and whether there is anything else to pass on. AI turns the replies into a record for the care team, and the patient confirms it.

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

To answer by voice, press the microphone in the message bar and allow the microphone. This works in Chrome, Edge and Safari.

The chat first asks for a patient ID and password. You can create them there, or continue as a guest.

Pick a language at the top, or just write in it: the chat changes by itself.

For weak eyesight or shaky hands, press **Easier to see and use** at the top (**Aa** on a phone). It has bigger text, stronger contrast, bigger buttons and questions read aloud in the chosen language, if the device has a voice for it. The choices are remembered on that device. **Go back** undoes the last answer, and a second tap by accident is ignored.

To play one of the 12 made-up test patients, open http://localhost:8000/?patient=T2 (any of T1 to T12) and type the replies from `data/patients.json`. This skips the sign-in. How each reply was read is then in `records/last_chat.json`, and the AI's test scores are at http://localhost:8000/results

## How it works

For each reply:

1. **Safety rule (code).** If the reply contains "chest pain", "can't breathe" or "fainted", the chat stops and shows a fixed message to call 911. This runs before the AI.
2. **AI reads the reply** and fills in a form: the value, and the exact words it relied on. It also flags emergencies said in other words, requests for medical advice, replies that are off topic, and likely typos. Plain answers such as "0", "zero" or a tapped number skip this step.
3. **Code checks the AI.** Did the patient really say those words? Did they say that number? Is it in range? If not, the chat asks again in a way that fits: it explains the question, or guides the patient back if they strayed. Sleep given as times is worked out by code. If the AI misses an emergency or can't be reached, a backup list of phrases still stops the chat.
4. **The patient confirms** the summary, or fixes it.

If a symptom looks misspelled, such as "sour throat", the chat asks "did you mean sore throat?" and never asks about the same word twice. The AI suggests the spelling, and code allows it only if the two words are nearly the same. That word is the only thing from the AI that the patient sees. Every sentence is fixed text in `questions.json`, `checkin/engine.py` or `checkin/safety.py`, with fixed translations in `languages/`.

**Patients who come back.** A patient can make an ID, such as `P-4821`, and a short password, and say what they want to be called. Next time, the chat signs them in with the ID and password, greets them by that name and starts from their last confirmed check-in: "Last time your mood was low. Is it the same today?" A yes keeps last time's answer, a no asks the full question, and anything else is read as a new answer. If an old symptom is still there, it also asks about new ones. The name shows only after the right password, and it is on the report beside the ID. Sign-in uses no AI, and the emergency phrases still work during it.

Their check-ins are kept in a small SQLite database, `records/patients.db`, with linked tables: patients, check-ins, answers, and questions for the care team. Passwords are stored only in scrambled form (salted scrypt). **For a guest, nothing is saved:** the record is shown on screen and is gone when the app stops.

In another language, every step works the same way, and the emergency phrases of all four languages are always checked. The record keeps the patient's own words, with an English translation beside them that is marked as written by AI. A new question shows in English until its translation is added to `languages/`.

| File | What it does |
|---|---|
| `questions.json` | The questions. Add or change one here |
| `checkin/safety.py` | Emergency phrases and the fixed messages |
| `checkin/ai.py` | The AI step and its instructions |
| `checkin/checks.py` | The checks on the AI |
| `checkin/wording.py` | Hides swear words on screen and in the record |
| `checkin/engine.py` | The conversation and the record |
| `checkin/memory.py` | The database of patients and their check-ins |
| `languages/`, `checkin/languages.py` | Spanish, French and Hindi: every sentence, the emergency phrases, and the words for yes, no and numbers |
| `app.py`, `static/` | The web server and the screens |
| `checkin/rules_only.py` | A version with no AI, used only for comparison in the scores |
| `evaluate.py`, `data/` | Scores the AI on 12 test patients, 46 extra replies, 18 replies in other languages and a blind set |
| `tests/` | Tests for the code around the AI, using a stand-in for the AI |

Finished check-ins of signed-in and test patients are also saved as files in `records/` on your own computer. Each one has the patient's ID, the times, the five fields from the Record tab, and the patient's own words beside them. A "look at first" line lists high pain, very low mood, very little sleep and questions for the care team. Its limits are fixed numbers in `questions.json` that we chose, not medical advice. "Anything else" is included only if the patient added something.

## Check how well it works

- `python evaluate.py` scores the real AI and takes about 12 minutes on the free limit. See the results at http://localhost:8000/results
- `python evaluate.py T7 X3` runs only those cases.
- `python -m pytest` tests the code without using AI.

## What doesn't work yet, and what is made up

- All patients and replies are made up.
- The record is saved on this computer. It isn't sent to anyone, and nobody watches the chat.
- The phrase rule can't tell "no chest pain" from "chest pain", so it stops for both, on purpose.
- Emergencies said in other words depend on the AI, so some could be missed.
- Mood words become a number by the AI's judgment, so the patient confirms it.
- The sign-in is for a demo, not for real health data. Three wrong passwords only send the patient back to the start, so short passwords can be guessed, a lost password can't be reset, and the database itself isn't encrypted.
- The test patients skip the sign-in, because each does one check-in.
- Talking uses the browser's own speech recognition, which may send the sound to the browser's maker. It can mishear, so the patient sees the words before sending them. For safety, the emergency rule also reads the browser's other guesses.
- Swear words are hidden with a word list, so unusual spellings can slip through.
- It speaks English, Spanish, French and Hindi. Claude wrote the translations and no native speaker has checked them. They need that check before anyone relies on them, above all the emergency phrases.
- Test patients, the notes on how each reply was read and the record are in English, because they are for the care team and the judges.

## Tools used

Python, FastAPI, Uvicorn, HTTPX, python-dotenv and pytest. The typeface is Atkinson Hyperlegible Next, made by the Braille Institute for people with low vision, under the licence in `static/fonts/`. The AI model is Gemini, through its free tier. Claude helped write the code.

## Rules for this repo

- Made-up patients and made-up names only. Never enter real health information, including your own.
- Keep API keys in `.env`, which Git ignores.
- Leave names, schools and employers out of the code and commit messages.
- Don't add an open-source licence.
