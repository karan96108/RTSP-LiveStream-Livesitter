import React, { useEffect, useRef, useState } from "react";
import axios from "axios";
import Hls from "hls.js";
import { Rnd } from "react-rnd";

const API_BASE = "http://localhost:5000";

const defaultOverlay = {
  type: "text",
  content: "Sample overlay",
  position: { x: 40, y: 40 },
  size: { width: 220, height: 90 }
};

export default function App() {
  const videoRef = useRef(null);
  const hlsRef = useRef(null);
  const [rtspUrl, setRtspUrl] = useState("");
  const [status, setStatus] = useState("Idle");
  const [overlays, setOverlays] = useState([]);
  const [newOverlay, setNewOverlay] = useState(defaultOverlay);

  useEffect(() => {
    fetchOverlays();
    return () => {
      if (hlsRef.current) {
        hlsRef.current.destroy();
      }
    };
  }, []);

  const fetchOverlays = async () => {
    const response = await axios.get(`${API_BASE}/api/overlays`);
    setOverlays(response.data);
  };

  const waitForHls = async (attempts = 60, delayMs = 500) => {
    for (let attempt = 0; attempt < attempts; attempt += 1) {
      try {
        const response = await axios.get(`${API_BASE}/api/stream/status`, {
          headers: { "Cache-Control": "no-cache" },
          timeout: 2000
        });
        if (response.data.ready) {
          return { ready: true };
        }
        if (!response.data.running && response.data.error) {
          return { ready: false, error: response.data.error };
        }
      } catch (error) {
        return { ready: false, error: "Failed to check stream status." };
      }
      await new Promise((resolve) => setTimeout(resolve, delayMs));
    }
    return { ready: false };
  };

  const startStream = async () => {
    if (!rtspUrl) {
      setStatus("Please enter an RTSP URL.");
      return;
    }
    setStatus("Starting stream...");
    let response;
    try {
      response = await axios.post(`${API_BASE}/api/stream/start`, { rtspUrl });
    } catch (error) {
      const message =
        error?.response?.data?.message ||
        error?.response?.data?.error ||
        "Failed to start stream. Check the backend logs.";
      setStatus(message);
      return;
    }
    const hlsUrl = `${API_BASE}${response.data.hlsUrl}`;
    const readiness = await waitForHls();
    if (!readiness.ready) {
      setStatus(readiness.error || "Stream not ready yet. Try again in a moment.");
      return;
    }
    attachStream(hlsUrl);
    setStatus("Streaming");
  };

  const stopStream = async () => {
    await axios.post(`${API_BASE}/api/stream/stop`);
    if (hlsRef.current) {
      hlsRef.current.destroy();
      hlsRef.current = null;
    }
    if (videoRef.current) {
      videoRef.current.removeAttribute("src");
      videoRef.current.load();
    }
    setStatus("Stopped");
  };

  const attachStream = (hlsUrl) => {
    if (!videoRef.current) return;

    if (Hls.isSupported()) {
      const hls = new Hls();
      hls.loadSource(hlsUrl);
      hls.attachMedia(videoRef.current);
      hlsRef.current = hls;
    } else {
      videoRef.current.src = hlsUrl;
    }
  };

  const addOverlay = async () => {
    const response = await axios.post(`${API_BASE}/api/overlays`, newOverlay);
    setOverlays((prev) => [...prev, response.data]);
    setNewOverlay(defaultOverlay);
  };

  const updateOverlay = async (overlayId, updates) => {
    const response = await axios.put(`${API_BASE}/api/overlays/${overlayId}`, updates);
    setOverlays((prev) => prev.map((overlay) => (overlay.id === overlayId ? response.data : overlay)));
  };

  const deleteOverlay = async (overlayId) => {
    await axios.delete(`${API_BASE}/api/overlays/${overlayId}`);
    setOverlays((prev) => prev.filter((overlay) => overlay.id !== overlayId));
  };

  return (
    <div className="page">
      <header className="header">
        <div>
          <h1>RTSP Livestream Overlay</h1>
          <p>Stream RTSP video and manage overlays in real time.</p>
        </div>
        <div className="status">Status: {status}</div>
      </header>

      <section className="stream-section">
        <div className="stream-controls">
          <label>
            RTSP URL
            <input
              type="text"
              value={rtspUrl}
              onChange={(event) => setRtspUrl(event.target.value)}
              placeholder="rtsp://"
            />
          </label>
          <div className="button-row">
            <button onClick={startStream}>Play</button>
            <button className="secondary" onClick={stopStream}>
              Stop
            </button>
          </div>
          <p className="hint">RTSP streams are converted to HLS by the backend.</p>
        </div>

        <div className="video-wrapper">
          <div className="video-surface">
            <video ref={videoRef} controls playsInline />
            {overlays.map((overlay) => (
              <Rnd
                key={overlay.id}
                bounds="parent"
                size={{ width: overlay.size.width, height: overlay.size.height }}
                position={{ x: overlay.position.x, y: overlay.position.y }}
                onDragStop={(_, data) =>
                  updateOverlay(overlay.id, {
                    position: { x: data.x, y: data.y }
                  })
                }
                onResizeStop={(_, __, ref, ___, position) =>
                  updateOverlay(overlay.id, {
                    size: { width: ref.offsetWidth, height: ref.offsetHeight },
                    position
                  })
                }
                className="overlay"
              >
                <div className="overlay-content">
                  {overlay.type === "text" ? (
                    <span>{overlay.content}</span>
                  ) : (
                    <img src={overlay.content} alt="overlay" />
                  )}
                  <button className="delete" onClick={() => deleteOverlay(overlay.id)}>
                    ✕
                  </button>
                </div>
              </Rnd>
            ))}
          </div>
        </div>
      </section>

      <section className="overlay-section">
        <h2>Create overlay</h2>
        <div className="overlay-form">
          <label>
            Type
            <select
              value={newOverlay.type}
              onChange={(event) =>
                setNewOverlay((prev) => ({ ...prev, type: event.target.value }))
              }
            >
              <option value="text">Text</option>
              <option value="image">Image</option>
            </select>
          </label>
          <label>
            Content
            <input
              type="text"
              value={newOverlay.content}
              onChange={(event) =>
                setNewOverlay((prev) => ({ ...prev, content: event.target.value }))
              }
              placeholder={newOverlay.type === "image" ? "https://..." : "Overlay text"}
            />
          </label>
          <label>
            Width
            <input
              type="number"
              value={newOverlay.size.width}
              onChange={(event) =>
                setNewOverlay((prev) => ({
                  ...prev,
                  size: { ...prev.size, width: Number(event.target.value) }
                }))
              }
            />
          </label>
          <label>
            Height
            <input
              type="number"
              value={newOverlay.size.height}
              onChange={(event) =>
                setNewOverlay((prev) => ({
                  ...prev,
                  size: { ...prev.size, height: Number(event.target.value) }
                }))
              }
            />
          </label>
          <button className="primary" onClick={addOverlay}>
            Add overlay
          </button>
        </div>
      </section>
    </div>
  );
}
