import os
import signal
import subprocess
import shutil
import time
from datetime import datetime
from uuid import uuid4

from bson import ObjectId
from flask import Flask, jsonify, request, send_from_directory
from flask_cors import CORS
from pymongo import MongoClient
from werkzeug.exceptions import HTTPException

HLS_DIR = os.path.join(os.path.dirname(__file__), "static", "hls")
HLS_PLAYLIST = os.path.join(HLS_DIR, "stream.m3u8")
FFMPEG_LOG = os.path.join(HLS_DIR, "ffmpeg.log")
STARTUP_TIMEOUT_SEC = int(os.environ.get("HLS_STARTUP_TIMEOUT", "10"))

app = Flask(__name__)
CORS(
    app,
    resources={
        r"/api/*": {"origins": ["http://localhost:5173"]},
        r"/hls/*": {"origins": ["http://localhost:5173"]},
    },
    supports_credentials=False,
    methods=["GET", "POST", "PUT", "DELETE", "OPTIONS"],
    allow_headers=["Content-Type", "Authorization", "Cache-Control"],
)


@app.errorhandler(Exception)
def handle_exception(exc):
    if isinstance(exc, HTTPException):
        return jsonify({"error": exc.name, "message": exc.description}), exc.code
    return jsonify({"error": "Internal Server Error", "message": str(exc)}), 500

mongo_uri = os.environ.get("MONGO_URI", "mongodb://localhost:27017")
mongo_db = os.environ.get("MONGO_DB", "rtsp_overlay")

ffmpeg_process = None
ffmpeg_transport = None


class MongoOverlayStore:
    def __init__(self, uri, db_name):
        client = MongoClient(uri, serverSelectionTimeoutMS=2000)
        client.admin.command("ping")
        self.collection = client[db_name].overlays

    def list(self):
        return list(self.collection.find().sort("createdAt", 1))

    def create(self, overlay):
        result = self.collection.insert_one(overlay)
        overlay["_id"] = result.inserted_id
        return overlay

    def update(self, overlay_id, update):
        self.collection.update_one({"_id": ObjectId(overlay_id)}, {"$set": update})
        return self.collection.find_one({"_id": ObjectId(overlay_id)})

    def delete(self, overlay_id):
        result = self.collection.delete_one({"_id": ObjectId(overlay_id)})
        return result.deleted_count > 0


class InMemoryOverlayStore:
    def __init__(self):
        self._overlays = {}

    def list(self):
        return sorted(self._overlays.values(), key=lambda item: item.get("createdAt", ""))

    def create(self, overlay):
        overlay["_id"] = uuid4().hex
        self._overlays[overlay["_id"]] = overlay
        return overlay

    def update(self, overlay_id, update):
        overlay = self._overlays.get(overlay_id)
        if not overlay:
            return None
        overlay.update(update)
        return overlay

    def delete(self, overlay_id):
        return self._overlays.pop(overlay_id, None) is not None


def _get_overlay_store():
    try:
        return MongoOverlayStore(mongo_uri, mongo_db)
    except Exception:
        return InMemoryOverlayStore()


overlay_store = _get_overlay_store()


def _hls_ready():
    return os.path.exists(HLS_PLAYLIST) and os.path.getsize(HLS_PLAYLIST) > 0


def _wait_for_hls_ready(timeout_sec):
    deadline = time.time() + timeout_sec
    while time.time() < deadline:
        if _hls_ready():
            return True
        time.sleep(0.5)
    return False


def _tail_log(path, max_bytes=4000):
    try:
        with open(path, "rb") as log_file:
            log_file.seek(0, os.SEEK_END)
            file_size = log_file.tell()
            log_file.seek(max(file_size - max_bytes, 0), os.SEEK_SET)
            return log_file.read().decode("utf-8", errors="replace")
    except Exception:
        return ""


def _serialize_overlay(overlay):
    return {
        "id": str(overlay["_id"]),
        "type": overlay["type"],
        "content": overlay["content"],
        "position": overlay["position"],
        "size": overlay["size"],
        "createdAt": overlay.get("createdAt"),
    }


@app.route("/api/overlays", methods=["GET"])
def list_overlays():
    overlays = overlay_store.list()
    return jsonify([_serialize_overlay(overlay) for overlay in overlays])


@app.route("/api/overlays", methods=["POST"])
def create_overlay():
    data = request.get_json(force=True)
    overlay = {
        "type": data.get("type", "text"),
        "content": data.get("content", ""),
        "position": data.get("position", {"x": 40, "y": 40}),
        "size": data.get("size", {"width": 200, "height": 80}),
        "createdAt": datetime.utcnow().isoformat(),
    }
    created = overlay_store.create(overlay)
    return jsonify(_serialize_overlay(created)), 201


@app.route("/api/overlays/<overlay_id>", methods=["PUT"])
def update_overlay(overlay_id):
    data = request.get_json(force=True)
    update = {
        "type": data.get("type"),
        "content": data.get("content"),
        "position": data.get("position"),
        "size": data.get("size"),
    }
    update = {key: value for key, value in update.items() if value is not None}
    overlay = overlay_store.update(overlay_id, update)
    if not overlay:
        return jsonify({"error": "Overlay not found"}), 404
    return jsonify(_serialize_overlay(overlay))


@app.route("/api/overlays/<overlay_id>", methods=["DELETE"])
def delete_overlay(overlay_id):
    if not overlay_store.delete(overlay_id):
        return jsonify({"error": "Overlay not found"}), 404
    return jsonify({"status": "deleted"})


@app.route("/api/stream/start", methods=["POST"])
def start_stream():
    global ffmpeg_process, ffmpeg_transport
    data = request.get_json(force=True)
    rtsp_url = data.get("rtspUrl")
    if not rtsp_url:
        return jsonify({"error": "rtspUrl is required"}), 400

    ffmpeg_path = os.environ.get("FFMPEG_PATH") or shutil.which("ffmpeg")
    if not ffmpeg_path:
        return jsonify(
            {
                "error": "ffmpeg not found",
                "message": "Install ffmpeg and add it to PATH, or set FFMPEG_PATH.",
            }
        ), 500

    os.makedirs(HLS_DIR, exist_ok=True)
    for file_name in os.listdir(HLS_DIR):
        if file_name.endswith(".ts") or file_name.endswith(".m3u8"):
            os.remove(os.path.join(HLS_DIR, file_name))

    if ffmpeg_process and ffmpeg_process.poll() is None:
        ffmpeg_process.send_signal(signal.SIGTERM)
        ffmpeg_process = None

    def _start_ffmpeg(transport):
        hls_path = HLS_PLAYLIST
        log_path = FFMPEG_LOG
        command = [
            ffmpeg_path,
            "-loglevel",
            "info",
            "-rtsp_transport",
            transport,
            "-i",
            rtsp_url,
            "-map",
            "0:v:0",
            "-map",
            "0:a:0?",
            "-c:v",
            "libx264",
            "-preset",
            "veryfast",
            "-tune",
            "zerolatency",
            "-c:a",
            "aac",
            "-ar",
            "44100",
            "-f",
            "hls",
            "-hls_time",
            "2",
            "-hls_list_size",
            "6",
            "-hls_flags",
            "delete_segments+append_list",
            hls_path,
        ]
        log_file = open(log_path, "wb")
        process = subprocess.Popen(
            command,
            stdout=subprocess.DEVNULL,
            stderr=log_file,
        )
        log_file.close()
        return process

    last_error = None
    for transport in ("tcp", "udp"):
        try:
            ffmpeg_process = _start_ffmpeg(transport)
            ffmpeg_transport = transport
        except Exception as exc:
            last_error = str(exc)
            ffmpeg_process = None
            ffmpeg_transport = None
            continue

        if _wait_for_hls_ready(STARTUP_TIMEOUT_SEC):
            return jsonify(
                {
                    "status": "started",
                    "hlsUrl": "/hls/stream.m3u8",
                    "transport": transport,
                }
            )

        if ffmpeg_process and ffmpeg_process.poll() is None:
            ffmpeg_process.send_signal(signal.SIGTERM)
        ffmpeg_process = None
        ffmpeg_transport = None
        last_error = "HLS playlist not created."

    return (
        jsonify(
            {
                "error": "Failed to start stream",
                "message": last_error or "Check backend/static/hls/ffmpeg.log for details.",
                "logTail": _tail_log(FFMPEG_LOG),
            }
        ),
        500,
    )


@app.route("/api/stream/stop", methods=["POST"])
def stop_stream():
    global ffmpeg_process, ffmpeg_transport
    if ffmpeg_process and ffmpeg_process.poll() is None:
        ffmpeg_process.send_signal(signal.SIGTERM)
        ffmpeg_process = None
        ffmpeg_transport = None
        return jsonify({"status": "stopped"})
    return jsonify({"status": "not_running"})


@app.route("/api/stream/status", methods=["GET"])
def stream_status():
    ready = _hls_ready()
    running = ffmpeg_process is not None and ffmpeg_process.poll() is None
    payload = {"ready": ready, "running": running, "transport": ffmpeg_transport}
    if not ready:
        payload["logTail"] = _tail_log(FFMPEG_LOG)
    if not ready and not running:
        payload["error"] = "Stream not running. Check the RTSP URL and ffmpeg log."
    return jsonify(payload)


@app.route("/hls/<path:filename>")
def serve_hls(filename):
    return send_from_directory(HLS_DIR, filename)


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=5000, debug=True)
