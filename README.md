# RTSP Livestream Overlay Web Application

This project provides a full-stack RTSP livestream player with real-time, draggable overlays. The backend (Flask + MongoDB) converts RTSP into HLS for browser playback and exposes CRUD APIs to manage overlays. The frontend (React) renders the video feed and lets users add, move, resize, and delete overlay elements.

## Tech Stack
- **Backend**: Python (Flask), MongoDB
- **Frontend**: React + Vite
- **Streaming**: RTSP input converted to HLS via FFmpeg

## Prerequisites
- Python 3.10+
- Node.js 18+
- MongoDB running locally or via a hosted URI (optional, see fallback below)
- FFmpeg installed and available on your PATH

## Backend Setup
```bash
cd backend
python -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

Set environment variables if needed:
```bash
export MONGO_URI="mongodb://localhost:27017"
export MONGO_DB="rtsp_overlay"
```

If you do not have MongoDB installed locally, you can either:
- Run MongoDB via Docker:
  ```bash
  docker run --name rtsp-mongo -p 27017:27017 -d mongo:7
  ```
- Skip MongoDB: the backend automatically falls back to an in-memory store (data resets on restart).

Run the backend:
```bash
python app.py
```

The API runs on `http://localhost:5000` and serves HLS output at `/hls/stream.m3u8`.

## Frontend Setup
```bash
cd frontend
npm install
npm run dev
```

Open `http://localhost:5173` in your browser.

## Using the Application
1. Enter an RTSP URL (for example from RTSP.me or a local RTSP source).
2. Click **Play** to start the RTSP-to-HLS conversion and begin playback.
3. Use **Create overlay** to add text or image overlays.
4. Drag overlays directly on the video surface and resize them using handles.
5. Click the **✕** button on an overlay to delete it.

## API Documentation
Base URL: `http://localhost:5000`

### Create Overlay
`POST /api/overlays`
```json
{
  "type": "text",
  "content": "Live now",
  "position": { "x": 40, "y": 40 },
  "size": { "width": 220, "height": 90 }
}
```

### Read Overlays
`GET /api/overlays`

### Update Overlay
`PUT /api/overlays/:id`
```json
{
  "position": { "x": 120, "y": 80 },
  "size": { "width": 260, "height": 110 }
}
```

### Delete Overlay
`DELETE /api/overlays/:id`

### Start Stream
`POST /api/stream/start`
```json
{
  "rtspUrl": "rtsp://example.com/stream"
}
```

### Stop Stream
`POST /api/stream/stop`

## Notes
- FFmpeg is required to perform RTSP to HLS conversion. If FFmpeg is not installed, the stream cannot be started.
- The backend currently stores overlays in MongoDB and serves HLS segments from `backend/static/hls`.

## Demo Video Checklist
Record the following for the submission demo:
- Starting the backend and frontend
- Playing an RTSP stream
- Creating, updating, and deleting overlays
- Demonstrating real-time overlay drag and resize behavior
