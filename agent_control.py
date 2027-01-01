"""Owner-controlled agent enrollment. No remote execution in protocol v1."""
from __future__ import annotations

from collections import deque
import hashlib
import hmac
import secrets
import time
import ssl

from flask import Flask, Response, jsonify, request

from agent_protocol import MAX_BODY, PROTOCOL_VERSION, encode, identity, verify
from agent_operations import OperationBroker
from agent_sync import SyncTracker

INVITATION_TTL = 600
PENDING_TTL = 600
CHALLENGE_TTL = 60
ONLINE_TTL = 45
MAX_AGENTS = 128
MAX_PENDING = 32
MAX_CHALLENGES = 256


class AgentError(ValueError):
    def __init__(self, message, status=400):
        super().__init__(message)
        self.status = status


class AgentRegistry:
    """Caller serializes every method using the app's configuration lock.

    Persisted state is passed explicitly, so mutations participate in the same
    encrypted read/modify/write transaction as all other application settings.
    Challenges, rate limits and presence never leave memory.
    """

    def __init__(self):
        self.challenges = {}
        self.attempts = {}
        self.global_attempts = deque()
        self.presence = {}
        self.broker = OperationBroker()
        # Delivery tracking for remote desired-state operations. Adopted once per
        # process from the encrypted config; a restart therefore turns pending
        # deliveries into unknown rather than replaying them.
        self.sync = SyncTracker()
        self.sync_adopted = False

    @staticmethod
    def state(config):
        return config.setdefault("agent_control", {"agents": {}, "invitations": []})

    def sync_tracker(self, config):
        """Lazily adopt persisted sync state exactly once per process."""
        if not self.sync_adopted:
            self.sync = SyncTracker(config.get("agent_sync"))
            self.sync_adopted = True
        return self.sync

    def refresh_sync(self, config):
        """Map broker expiry/loss onto pending sync states; never replay work.

        Called from read paths so an operation that expired or was lost with a
        dashboard/agent restart is surfaced as unknown instead of staying
        pending. Terminal states are never downgraded; stale operations from
        an older generation are left to note_result's generation gate (a newer
        full-set delivery confirms them instead)."""
        tracker = self.sync_tracker(config)
        # Expire stale operations first so a disconnected agent's lost delivery
        # surfaces as unknown on read paths instead of staying pending forever.
        self.broker.expire()
        for operation_id, record in list(tracker.to_state()["operations"].items()):
            operation = self.broker.operations.get(operation_id)
            if operation is not None and operation["status"] in ("queued", "dispatched",
                                                                  "succeeded", "failed"):
                continue
            if not isinstance(record, dict):
                continue
            if not any((tracker.snapshot(item) or {}).get("state") == "pending"
                       for item in record.get("definitions") or []):
                continue
            tracker.note_result(record.get("agent", ""), operation_id, "unknown",
                                "Delivery outcome unknown; inspect model state before retrying.")

    def issue_invitation(self, config, ca_certificate=None):
        state = self.state(config)
        now = time.time()
        state["invitations"] = [item for item in state["invitations"] if item["expires_at"] > now]
        if len(state["invitations"]) >= 8:
            raise AgentError("At most eight invitations may be active.", 409)
        code = secrets.token_urlsafe(32)
        expiry = now + INVITATION_TTL
        state["invitations"].append({
            "digest": hashlib.sha256(code.encode("ascii")).hexdigest(), "expires_at": expiry})
        result = {"code": code, "expires_at": expiry}
        if ca_certificate is not None:
            fingerprint = hashlib.sha256(ssl.PEM_cert_to_DER_cert(
                ca_certificate.decode("ascii"))).hexdigest()
            result["enrollment_token"] = f"os1.{code}.{fingerprint}"
        return result

    def challenge(self, public_key, ip):
        key_id = identity(public_key)
        now = time.monotonic()
        self.challenges = {key: item for key, item in self.challenges.items() if item[0] > now}
        self.attempts = {key: values for key, values in self.attempts.items()
                         if values and values[-1] > now - 60}
        while self.global_attempts and self.global_attempts[0] <= now - 60:
            self.global_attempts.popleft()
        if len(self.global_attempts) >= 240:
            raise AgentError("Agent listener busy. Retry later.", 429)
        self.global_attempts.append(now)
        attempts = self.attempts.setdefault(ip, deque())
        while attempts and attempts[0] <= now - 60:
            attempts.popleft()
        if len(attempts) >= 20 or len(self.challenges) >= MAX_CHALLENGES:
            raise AgentError("Too many agent requests. Retry later.", 429)
        attempts.append(now)
        nonce = encode(secrets.token_bytes(32))
        self.challenges[nonce] = (now + CHALLENGE_TTL, key_id, ip)
        return {"nonce": nonce, "protocol": PROTOCOL_VERSION}

    def check_in(self, config, body, ip):
        # Consume before verification: even invalid proofs cannot replay a nonce.
        nonce = body.get("nonce")
        challenge = self.challenges.pop(nonce, None) if isinstance(nonce, str) else None
        if challenge is None or challenge[0] <= time.monotonic() or challenge[2] != ip:
            raise AgentError("Invalid or expired agent challenge.", 401)
        try:
            key_id = verify(body)
        except ValueError as exc:
            raise AgentError(str(exc), 401) from exc
        if key_id != challenge[1]:
            raise AgentError("Agent identity mismatch.", 401)
        state = self.state(config)
        agents = state["agents"]
        record = agents.get(key_id)
        now = time.time()
        changed = False
        if record and record["status"] in ("blocked", "revoked"):
            raise AgentError("Agent access blocked or revoked.", 403)
        if record and record["status"] == "pending" and record["request_expires_at"] <= now:
            record = {**record, "status": "denied"}
        if record is None or record["status"] == "denied":
            code = body.get("invitation", "")
            digest = hashlib.sha256(code.encode("utf-8")).hexdigest()
            invitation = next((item for item in state["invitations"]
                               if item["expires_at"] > now
                               and hmac.compare_digest(item["digest"], digest)), None)
            if invitation is None:
                raise AgentError("A fresh enrollment invitation is required.", 403)
            if len(agents) >= MAX_AGENTS and record is None:
                raise AgentError("Agent registry is full.", 409)
            if sum(item["status"] == "pending" and item["request_expires_at"] > now
                   for item in agents.values()) >= MAX_PENDING:
                raise AgentError("Too many pending agents.", 409)
            state["invitations"].remove(invitation)
            record = {
                "id": key_id, "public_key": body["public_key"], "name": body["name"].strip(),
                "platform": body["platform"], "version": body["version"], "ip": ip,
                "status": "pending", "requested_at": now, "request_expires_at": now + PENDING_TTL,
            }
            agents[key_id] = record
            changed = True
        if record["status"] == "approved":
            # No executable definitions, secrets or arbitrary commands are returned.
            capabilities = body.get("capabilities", [])
            self.presence[key_id] = {"last_seen": now, "ip": ip, "version": body["version"],
                                     "capabilities": capabilities}
            results = body.get("results", [])
            try:
                commands, acknowledged = self.broker.exchange(key_id, capabilities, results)
            except ValueError as exc:
                raise AgentError(str(exc)) from exc
            # Mirror agent-reported outcomes onto delivery states. Only operations
            # tracked at the agent's current generation advance; stale results are
            # ignored so an older reconcile cannot overwrite a newer edit.
            tracker = self.sync_tracker(config)
            for result in results:
                if (isinstance(result, dict) and tracker.note_result(
                        key_id, result.get("id"), result.get("status"), result.get("error", ""))):
                    changed = True
            if changed:
                config["agent_sync"] = tracker.to_state()
        else:
            commands, acknowledged = [], []
        result = {"status": record["status"], "id": key_id, "protocol": PROTOCOL_VERSION,
                  "heartbeat_seconds": 5 if record["status"] == "approved" else 15,
                  "remote_execution": True}
        # Keep enrollment-only clients compatible.
        if "operations_v1" in body.get("capabilities", []) and record["status"] == "approved":
            result.update(operations=commands, acknowledged=acknowledged)
        return result, changed

    def action(self, config, key_id, action, fingerprint=None):
        record = self.state(config)["agents"].get(key_id)
        if record is None:
            raise AgentError("Agent not found.", 404)
        if action == "approve":
            if record["status"] != "pending" or record["request_expires_at"] <= time.time():
                raise AgentError("Only an unexpired pending request can be approved.", 409)
            if (not isinstance(fingerprint, str) or len(fingerprint) != 64
                    or any(c not in "0123456789abcdef" for c in fingerprint)
                    or not hmac.compare_digest(fingerprint, key_id)):
                raise AgentError("Verify the full fingerprint shown on the agent before approving.", 400)
            record["status"] = "approved"
            record["approved_at"] = time.time()
        elif action == "deny":
            if record["status"] != "pending":
                raise AgentError("Only pending requests can be denied.", 409)
            record["status"] = "denied"
        elif action in ("block", "revoke"):
            record["status"] = "blocked" if action == "block" else "revoked"
            self.presence.pop(key_id, None)
        else:
            raise AgentError("Unsupported agent action.")

    def snapshot(self, config):
        now = time.time()
        result = []
        for record in self.state(config)["agents"].values():
            status = record["status"]
            if status == "pending" and record["request_expires_at"] <= now:
                status = "expired"
            presence = self.presence.get(record["id"], {})
            last_seen = presence.get("last_seen")
            result.append({
                key: record[key] for key in ("id", "name", "platform", "version", "ip")
            } | {"status": status, "ip": presence.get("ip", record["ip"]),
                 "version": presence.get("version", record["version"]),
                 "last_seen": last_seen,
                 "online": status == "approved" and last_seen is not None
                           and 0 <= now - last_seen < ONLINE_TTL,
                 "capabilities": presence.get("capabilities", []),
                 "remote_execution": True})
        return result

    def submit_operation(self, config, key_id, name, payload):
        if name == "reconcile":
            # Full-set reconciliation is delivered only through saved
            # definitions (/api/llm-servers): those routes validate the
            # complete affected host set, persist before queueing and track
            # delivery. A raw reconcile here could send a partial set and
            # make the agent stop models the dashboard still owns.
            raise AgentError("Host model sets are reconciled through saved definitions only.", 400)
        record = self.state(config)["agents"].get(key_id)
        if record is None:
            raise AgentError("Agent not found.", 404)
        presence = self.presence.get(key_id, {})
        if (record["status"] != "approved"
                or not 0 <= time.time() - presence.get("last_seen", 0) < ONLINE_TTL
                or "operations_v1" not in presence.get("capabilities", [])):
            raise AgentError("Agent must be approved, online and locally configured for operations.", 409)
        try:
            return self.broker.submit(key_id, name, payload)
        except ValueError as exc:
            raise AgentError(str(exc), 400) from exc


def create_agent_transport(registry, transaction, ca_certificate=None):
    """A deliberately separate HTTP surface; never exposes dashboard routes."""
    app = Flask("opencode_stats_agent_transport", static_folder=None)
    app.config["MAX_CONTENT_LENGTH"] = MAX_BODY

    @app.before_request
    def guard():
        if not request.is_secure:
            return jsonify(error="Agent connections require HTTPS."), 403
        if request.headers.get("Origin"):
            return jsonify(error="Browser requests are not accepted on the agent listener."), 403

    @app.after_request
    def headers(response):
        response.headers["Cache-Control"] = "no-store"
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Content-Security-Policy"] = "default-src 'none'; frame-ancestors 'none'"
        return response

    @app.errorhandler(AgentError)
    def agent_error(exc):
        return jsonify(error=str(exc)), exc.status

    @app.get("/agent/v1/trust")
    def trust():
        # Public CA material only. The untrusted first download must be
        # authenticated against the hash delivered in the owner's OTP.
        certificate = ca_certificate() if callable(ca_certificate) else ca_certificate
        if certificate is None:
            raise AgentError("Automatic CA enrollment is unavailable.", 503)
        return Response(certificate, mimetype="application/x-pem-file")

    @app.post("/agent/v1/challenge")
    def challenge():
        body = request.get_json(silent=True)
        if not isinstance(body, dict) or set(body) != {"public_key"}:
            raise AgentError("An agent public key is required.")
        try:
            return transaction(lambda config: (
                registry.challenge(body["public_key"], request.remote_addr), False))
        except ValueError as exc:
            if isinstance(exc, AgentError):
                raise
            raise AgentError(str(exc)) from exc

    @app.post("/agent/v1/check-in")
    def check_in():
        body = request.get_json(silent=True)
        if not isinstance(body, dict):
            raise AgentError("A signed agent message is required.")
        return transaction(lambda config: registry.check_in(config, body, request.remote_addr))

    return app
