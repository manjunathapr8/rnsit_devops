"""CampusPulse — interactive Flask web app built for DevOps CI/CD & K8s demos.

Features:
- Live container/pod identity (version, environment, hostname, uptime)
- Interactive DevOps flashcard tips (/api/tip)
- Classroom mood poll (/api/votes)
- Student shoutout wall (/api/notes)
- Health & readiness endpoints (/health, /ready)
- Real Prometheus metrics endpoint (/metrics)
- Some code change
"""

import os
import random
import socket
import threading
import time
from datetime import datetime, timezone

from flask import Flask, Response, jsonify, render_template, request
from prometheus_client import CONTENT_TYPE_LATEST, Counter, Histogram, generate_latest

from app.tips import DEVOPS_TIPS

# Bump this value live during the workshop and push to trigger GitHub Actions!
APP_VERSION = os.getenv("APP_VERSION", "1.0.0")
APP_ENV = os.getenv("APP_ENV", "local")
START_TIME = time.time()

POLL_OPTIONS = ("awesome", "learning", "curious", "need_coffee")
MAX_NOTES = 25
MAX_NOTE_LENGTH = 140

# Prometheus metrics (custom + HTTP request metrics)
HTTP_REQUESTS = Counter(
    "campuspulse_http_requests_total",
    "Total HTTP requests served by CampusPulse",
    ["method", "endpoint", "status"],
)
HTTP_LATENCY = Histogram(
    "campuspulse_request_duration_seconds",
    "HTTP request latency in seconds",
    ["endpoint"],
)
VOTES_COUNTER = Counter(
    "campuspulse_votes_total",
    "Total workshop mood poll votes",
    ["option"],
)
NOTES_COUNTER = Counter(
    "campuspulse_notes_total",
    "Total shoutout notes posted",
)
TIPS_SERVED_COUNTER = Counter(
    "campuspulse_tips_served_total",
    "Total DevOps flashcard tips served",
)


def create_app():
    app = Flask(__name__)

    # Thread-safe in-memory state (no external DB needed for free hands-on labs!)
    lock = threading.Lock()
    state = {
        "votes": {opt: 0 for opt in POLL_OPTIONS},
        "notes": [
            {
                "id": 1,
                "author": "Workshop Team",
                "message": "Welcome to Code to Cloud at RNSIT! Try changing APP_VERSION to trigger CI.",
                "created_at": datetime.now(timezone.utc).strftime("%H:%M UTC"),
            }
        ],
        "next_note_id": 2,
    }

    # --- Request timing & metrics hooks ---
    @app.before_request
    def start_timer():
        request._start_time = time.perf_counter()

    @app.after_request
    def record_metrics(response):
        endpoint = request.endpoint or "unknown"
        if endpoint != "metrics":
            HTTP_REQUESTS.labels(
                method=request.method,
                endpoint=endpoint,
                status=str(response.status_code),
            ).inc()
            start = getattr(request, "_start_time", None)
            if start is not None:
                HTTP_LATENCY.labels(endpoint=endpoint).observe(
                    max(0.0, time.perf_counter() - start)
                )
        return response

    def build_info():
        return {
            "app": "CampusPulse",
            "version": APP_VERSION,
            "environment": APP_ENV,
            "hostname": socket.gethostname(),
            "uptime_seconds": round(time.time() - START_TIME, 1),
            "tips_count": len(DEVOPS_TIPS),
        }

    # --- Web UI ---
    @app.route("/")
    def index():
        with lock:
            votes_snapshot = dict(state["votes"])
            notes_snapshot = list(state["notes"])
        return render_template(
            "index.html",
            info=build_info(),
            initial_tip=DEVOPS_TIPS[0],
            votes=votes_snapshot,
            notes=notes_snapshot,
            topics=sorted({t["topic"] for t in DEVOPS_TIPS}),
        )

    # --- REST API ---
    @app.route("/api/info")
    def api_info():
        return jsonify(build_info())

    @app.route("/api/tip")
    def api_tip():
        topic = (request.args.get("topic") or "").strip().lower()
        exclude_id = request.args.get("exclude", type=int)

        pool = DEVOPS_TIPS
        if topic and topic != "all":
            pool = [t for t in DEVOPS_TIPS if t["topic"].lower() == topic]
            if not pool:
                return jsonify({"error": f"Unknown topic: {topic}"}), 404

        if exclude_id is not None and len(pool) > 1:
            pool = [t for t in pool if t["id"] != exclude_id]

        tip = random.choice(pool)
        TIPS_SERVED_COUNTER.inc()
        return jsonify(tip)

    @app.route("/api/votes", methods=["GET"])
    def get_votes():
        with lock:
            return jsonify({"votes": dict(state["votes"]), "total": sum(state["votes"].values())})

    @app.route("/api/votes", methods=["POST"])
    def cast_vote():
        payload = request.get_json(silent=True) or {}
        option = str(payload.get("option", "")).strip().lower()
        if option not in POLL_OPTIONS:
            return jsonify({
                "error": "Invalid poll option.",
                "allowed": list(POLL_OPTIONS),
            }), 400

        with lock:
            state["votes"][option] += 1
            snapshot = dict(state["votes"])
        VOTES_COUNTER.labels(option=option).inc()
        return jsonify({"votes": snapshot, "total": sum(snapshot.values())})

    @app.route("/api/notes", methods=["GET"])
    def get_notes():
        with lock:
            return jsonify({"notes": list(state["notes"])})

    @app.route("/api/notes", methods=["POST"])
    def add_note():
        payload = request.get_json(silent=True) or {}
        author = str(payload.get("author", "")).strip()[:40] or "Anonymous"
        message = str(payload.get("message", "")).strip()

        if not message:
            return jsonify({"error": "Message cannot be empty."}), 400
        if len(message) > MAX_NOTE_LENGTH:
            return jsonify({
                "error": f"Message must be {MAX_NOTE_LENGTH} characters or fewer."
            }), 400

        with lock:
            note = {
                "id": state["next_note_id"],
                "author": author,
                "message": message,
                "created_at": datetime.now(timezone.utc).strftime("%H:%M UTC"),
            }
            state["next_note_id"] += 1
            state["notes"].insert(0, note)
            state["notes"] = state["notes"][:MAX_NOTES]
            notes_snapshot = list(state["notes"])

        NOTES_COUNTER.inc()
        return jsonify({"note": note, "notes": notes_snapshot}), 201

    # --- Kubernetes / ECS Probes ---
    @app.route("/health")
    def health():
        return jsonify({"status": "healthy", "version": APP_VERSION}), 200

    @app.route("/ready")
    def ready():
        return jsonify({"status": "ready", "environment": APP_ENV}), 200

    # --- Prometheus Metrics ---
    @app.route("/metrics")
    def metrics():
        return Response(generate_latest(), mimetype=CONTENT_TYPE_LATEST)

    return app


app = create_app()

if __name__ == "__main__":
    port = int(os.getenv("PORT", "5000"))
    app.run(host="0.0.0.0", port=port, debug=os.getenv("FLASK_DEBUG") == "1")
