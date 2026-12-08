# DataSwipe

DataSwipe is a mobile-first tool for preparing training datasets with swipe gestures. It supports video-frame quality, item transitions, pairwise preferences, individual response labeling, and text classification.

**Live app:** [dataswipe.digitalgardens.online](https://dataswipe.digitalgardens.online)

The public demo requires no registration or personal data. It accepts one source file up to 250 MB per IP address and automatically deletes demo uploads, extracted data, exports, and dataset metadata after three hours.

## What it does

In **Datasets**, swipe a row left to reveal the trash button and tap it to delete the dataset. Swipe back or tap outside the row to close the action.

### Video Frame Labeling

Choose **Frame Quality** for individual frames or **Item Transition** for product boundaries.

#### Frame Quality

1. Accepts common video formats such as MP4, MOV, WebM, AVI, and MKV.
2. Uses FFmpeg to inspect each video and extract JPEG frames at a configurable interval.
3. Generates lightweight thumbnails for a responsive mobile labeling interface.
4. Classifies frames as `GOOD` or `BAD` with swipes, buttons, or keyboard shortcuts.
5. Exports `labels.csv` or a ZIP containing frames, labels, and a machine-readable manifest.

#### Item Transition

1. Upload videos and generate candidates at the selected step (2 seconds by default), or upload videos with a JSON/CSV candidate manifest. Demo supports automatic generation from one video.
2. Compare up to three frames on each side of the candidate time and answer **Did the item change?** Play the clip with sound if needed. Use **Set boundary** or **Reset** to refine a **New item** decision. The clip and card show the refined time and whether it has synced.
3. Swipe right for **New item** and left for **Same item**. Use **No product**, **Uncertain**, **Skip**, or **Undo** as needed. Turning, measuring, folding, showing a tag, or briefly taking the same item off-screen are **Same item** unless the item being demonstrated changes.
4. After the last decision syncs, use **Labeling complete** to download the ZIP or keep reviewing. The ZIP contains JPEGs, `labels.csv`, and `manifest.json` (schema version 1). It includes all four classes and omits skipped and unlabeled candidates. The CSV and JSON use integer milliseconds. Group training splits by `video_sha256` to keep cards from the same source together.

### Preference Labeling

1. Imports JSONL or CSV records with `prompt`, `response_a`, and `response_b` fields.
2. Presents the prompt above two visually equal response columns.
3. Uses a left swipe for response A and a right swipe for response B.
4. Supports navigation, changing earlier choices, Undo, and an explicit Skip action.
5. Exports only decided pairs as DPO-compatible JSONL or CSV with `prompt`, `chosen`, and `rejected` fields. Skipped and unlabeled records are excluded.
6. Opens a dismissible completion summary at 100% while keeping every pair available for review and correction.

### Response Labeling (KTO)

1. Imports UTF-8 JSONL or CSV records with non-empty `prompt` and `completion` fields.
2. Shows one prompt and one response per card. Swipe left for BAD or right for GOOD; buttons, Skip, Undo, navigation, and keyboard shortcuts are available.
3. Exports only GOOD/BAD decisions as JSONL or CSV with `prompt,completion,label`. GOOD is boolean `true`, BAD is `false`; CSV uses lowercase `true`/`false`. Skip and unlabeled records are excluded.
4. Opens the same dismissible completion summary used by Preference Labeling.

### Text Classification

1. Imports UTF-8 JSONL or CSV records with a non-empty `text` field.
2. Requires two distinct category names at dataset creation. Swipe left for the first category or right for the second; names remain fixed.
3. Supports buttons, Skip, Undo, keyboard shortcuts, navigation, review, and the completion summary.
4. Exports labeled records in original order as JSONL or CSV with `text,label`, using the exact category name. Skip and unlabeled records are excluded.

Every decision is saved optimistically and synchronized with the backend. The mobile card view supports vertical reading of long responses without assigning Skip to a swipe gesture.

The UI shows processing progress while the backend probes videos, extracts frames, and builds thumbnails. The next frame gradually appears under the current card during a swipe, so labeling remains visually continuous.

## Technical overview

```text
Browser / PWA
    │ HTTPS
    ▼
Reverse proxy
    ├── React static application
    └── FastAPI API
            ├── SQLite metadata, decisions, and undo history
            ├── FFmpeg video processing
            └── Persistent filesystem storage
```

- **Frontend:** React, TypeScript, Vite, Framer Motion, PWA support.
- **Backend:** FastAPI, SQLite, FFmpeg/FFprobe, local persistent storage.
- **Deployment:** Docker Compose behind Nginx or Caddy with HTTPS.
- **Processing:** bounded background jobs with persisted progress and error state.
- **Exports:** DPO JSONL/CSV for preferences; KTO JSONL/CSV for responses; text,label JSONL/CSV for classification; CSV/ZIP for video-frame datasets.

All dataset, frame, preference, decision, progress, and deletion-deadline records live in SQLite. Original videos, extracted frames, thumbnails, and generated archives live under the configured data directory. Mount that directory as a persistent volume in production.

## Access model

DataSwipe has two access modes:

- **Owner:** a single account configured through environment variables. The password is stored only as an Argon2id hash. Owner datasets use the normal configured upload and storage limits.
- **Demo:** an anonymous, isolated session with one successful source-file upload up to 250 MB. It may be a video or a JSONL/CSV preference, response, or classification file. Demo sessions cannot read owner data or another demo session's data.

Demo limits are enforced by the backend. Used IP addresses are stored as keyed HMAC fingerprints rather than plaintext addresses, and the history survives dataset cleanup and container restarts. Failed uploads or processing errors release the reservation so the visitor can retry.

## Run with Docker

Create the environment file:

```bash
cp .env.example .env
```

Generate an Argon2id password hash:

```bash
python -c 'from getpass import getpass; from argon2 import PasswordHasher; print(PasswordHasher().hash(getpass("Password: ")))'
```

Set these required values in `.env`:

```dotenv
DATASWIPE_OWNER_LOGIN=your-login
DATASWIPE_PASSWORD_HASH='your-argon2id-hash'
DATASWIPE_SECRET=a-long-random-application-secret
DATASWIPE_DOMAIN=your-domain.example
```

Then start the stack:

```bash
docker compose up -d --build
```

`docker-compose.yml` includes Caddy for a standalone VPS. `docker-compose.prod.yml` is the variant used when the host already has a reverse proxy; it publishes the web container only on `127.0.0.1:8090` and keeps the API on the internal Docker network.

## Local development

Install FFmpeg first, then start FastAPI on port 8000 and Vite from `frontend/`. The Vite development server proxies `/api` and `/media` to the backend.

```bash
python -m venv .venv
source .venv/bin/activate
pip install -r backend/requirements.txt
uvicorn backend.app.main:app --reload --port 8000
```

In another terminal:

```bash
cd frontend
npm install
npm run dev
```

## Import format for item transitions

Use the uploaded video's filename, including its extension, as `video_id`. Use a unique `external_candidate_id` for every candidate. `candidate_ms` is measured from the beginning of the uploaded video. `source` describes how the candidate was selected. `transcript` is optional. DataSwipe calculates each source's SHA-256 from the uploaded bytes.

```json
{
  "schema_version": 1,
  "candidates": [
    {"video_id":"review.mp4","candidate_ms":12500,"external_candidate_id":"shf-17","source":"shf","transcript":"Next is a jacket."}
  ]
}
```

The UTF-8 CSV equivalent is:

```csv
video_id,candidate_ms,external_candidate_id,source,transcript
review.mp4,12500,shf-17,shf,Next is a jacket.
```

Item Transition requires FFprobe in addition to FFmpeg.

## Import format for preferences

JSONL uses one object per line:

```json
{"prompt":"Question or instruction","response_a":"First response","response_b":"Second response"}
```

CSV uses the same three names as its header. A synthetic 24-pair file for manual testing is included at [`examples/preference-sample.jsonl`](examples/preference-sample.jsonl).

## Import format for responses

JSONL uses one object per line:

```json
{"prompt":"Почему небо голубое?","completion":"Из-за рассеяния солнечного света в атмосфере."}
```

CSV uses `prompt,completion` as its header. Both formats must be UTF-8 encoded.

## Import format for text classification

JSONL uses one object per line:

```json
{"text":"Отличный сервис, рекомендую!"}
{"text":"Ужасное качество обслуживания."}
```

CSV uses `text` as its header. Both formats must be UTF-8 encoded. Category names are entered when creating the dataset.

## Controls

### Video frames

- `←` — mark as BAD
- `→` — mark as GOOD
- `J` / `K` — next / previous frame
- `Backspace` or `0` — clear the current label
- `Cmd/Ctrl+Z` — undo

### Item transitions

- `←` / `→` — **Same item** / **New item**
- `1` / `2` — **No product** / **Uncertain**
- `S` — Skip
- `J` / `K` — next / previous candidate
- `Cmd/Ctrl+Z` — undo the latest decision or boundary edit

### Preferences

- `←` — choose response A
- `→` — choose response B
- `J` / `K` — next / previous pair
- `Cmd/Ctrl+Z` — undo the latest choice or Skip
- `Skip` button — move on without a winner; the pair is omitted from training exports

### Responses

- `←` / `→` — BAD / GOOD
- `J` / `K` — next / previous response
- `Cmd/Ctrl+Z` — undo the latest label or Skip
- `Skip` button — move on without a label; the response is omitted from training exports

### Text classification

- `←` / `→` — first / second custom category
- `J` / `K` — next / previous text
- `Cmd/Ctrl+Z` — undo the latest label or Skip
- `Skip` button — omit the text from training exports

## Production notes

- Never commit `.env`, the SQLite database, uploaded videos, or generated datasets.
- Terminate HTTPS at a trusted reverse proxy and overwrite the internal client-IP header there. Do not trust a client-supplied forwarding header.
- Keep the API on the internal Docker network and expose only the web proxy.
- Back up the persistent data directory if owner datasets must survive disk or VPS failure.
- Automatic cleanup skips datasets while they are being processed or exported.
