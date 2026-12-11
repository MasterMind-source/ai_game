"""One UTF-8 NDJSON exchange per loopback connection."""

import json
import socket
import time
from collections.abc import Callable
from contextlib import contextmanager
from contextvars import ContextVar
from pathlib import Path

from .launcher import Ready

SETTLED = frozenset({"committed", "canceled", "selection_opened", "failed", "rejected"})
MAX_REPLY = 16 * 1024 * 1024


_cancel_check: ContextVar[Callable[[], None] | None] = ContextVar(
    "rpc_cancel_check", default=None
)


@contextmanager
def cancelable_requests(check: Callable[[], None] | None):
    token = _cancel_check.set(check)
    try:
        yield
    finally:
        _cancel_check.reset(token)


class ProtocolError(RuntimeError):
    def __init__(self, reply: dict):
        self.reply = reply
        self.code = reply.get("code")
        super().__init__(
            f"{self.code or 'Protocol error'}: {reply.get('message', reply)}"
        )


class Protocol04Client:
    def __init__(
        self,
        ready: Ready,
        *,
        request_timeout: float = 5,
        poll_interval: float = 0.04,
        identity_timeout: float | None = None,
    ):
        self.ready = ready
        self.request_timeout = request_timeout
        self.poll_interval = poll_interval
        self.on_ui_events: Callable[[list[dict]], None] | None = None
        # READY can reach the log before the scene attaches the RPC pump.
        self.identity = self.request("info", timeout=identity_timeout, retries=1)
        self.run_id: str | None = self.identity.get("runId")
        expected = dict(
            pid=ready.pid, port=ready.port, launchId=ready.launch_id, protocol="0.4"
        )
        if ready.protocol != "0.4" or any(
            self.identity.get(key) != value for key, value in expected.items()
        ):
            raise ProtocolError(
                {
                    "message": "info identity does not match READY",
                    "expected": expected,
                    "actual": self.identity,
                }
            )

    def verify_user_data(self, expected: Path) -> None:
        actual = self.identity.get("userDataDir")
        if not isinstance(actual, str) or Path(actual).resolve() != expected.resolve():
            raise ProtocolError(
                {"message": "Engine user data is outside its sandbox", "actual": actual}
            )

    def _exchange(self, request: bytes, timeout: float) -> dict:
        deadline = time.monotonic() + timeout
        check = _cancel_check.get()
        if check:
            check()
        with socket.create_connection(
            ("127.0.0.1", self.ready.port), timeout=timeout
        ) as peer:
            peer.settimeout(max(deadline - time.monotonic(), 0.001))
            peer.sendall(request)
            reply = bytearray()
            while not reply.endswith(b"\n"):
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    raise TimeoutError("Ninefold RPC response timed out")
                if check:
                    check()
                peer.settimeout(min(remaining, 0.1) if check else remaining)
                try:
                    chunk = peer.recv(65536)
                except TimeoutError:
                    if check:
                        continue
                    raise
                if not chunk:
                    raise ConnectionError(
                        "Ninefold closed the connection before a complete response"
                    )
                reply.extend(chunk)
                if len(reply) > MAX_REPLY:
                    raise ProtocolError(
                        {"message": "Ninefold response exceeded size limit"}
                    )
        result = json.loads(reply.decode("utf-8"))
        if not isinstance(result, dict):
            raise ProtocolError({"message": "Expected a JSON object"})
        return result

    def request(
        self, cmd: str, *, timeout: float | None = None, retries: int = 0, **fields
    ) -> dict:
        timeout = self.request_timeout if timeout is None else timeout
        for attempt in range(retries + 1):
            payload = (
                json.dumps(
                    dict(
                        cmd=cmd,
                        rpcDeadlineUnixMs=int((time.time() + timeout) * 1000),
                        **fields,
                    ),
                    ensure_ascii=False,
                    allow_nan=False,
                )
                + "\n"
            ).encode("utf-8")
            try:
                result = self._exchange(payload, timeout)
            except TimeoutError:
                if attempt == retries:
                    raise
                continue
            if result.get("ok") is not True:
                if result.get("code") == "ERR_TIMEOUT":
                    if attempt < retries:
                        continue
                    raise TimeoutError(result.get("message", f"{cmd} timed out"))
                raise ProtocolError(result)
            return result

    def info(self, *, timeout: float | None = None) -> dict:
        return self.request("info", timeout=timeout)

    def _poll(
        self,
        probe: Callable[[float], dict],
        ready: Callable[[dict], bool],
        timeout: float,
        label: str,
        *,
        allow_start_failure: bool = False,
    ) -> dict:
        deadline = time.monotonic() + timeout
        check = _cancel_check.get()
        while (remaining := deadline - time.monotonic()) > 0:
            if check:
                check()
            try:
                response = probe(min(remaining, self.request_timeout))
                if response.get("resetError"):
                    raise ProtocolError(
                        {"code": "ERR_RESET_FAILED", "message": response["resetError"]}
                    )
                if (
                    not allow_start_failure
                    and response.get("hostPhase") == "start_failed"
                ):
                    raise ProtocolError(
                        {
                            "message": response.get(
                                "startError", "Ninefold startup failed"
                            )
                        }
                    )
                if ready(response):
                    return response
            except TimeoutError:
                pass
            time.sleep(min(self.poll_interval, max(0, deadline - time.monotonic())))
        raise TimeoutError(f"Timed out waiting for {label}")

    def start(
        self,
        *,
        timeout: float = 45,
        on_poll: Callable[[], None] | None = None,
        **config,
    ) -> dict:
        def ready_probe(t):
            if on_poll:
                on_poll()
            return self.info(timeout=t)

        if self.identity.get("launchMode") == "rpc":
            info = self._poll(
                ready_probe,
                lambda info: info["hostPhase"] in {"menu_ready", "starting", "in_run"},
                timeout,
                "RPC start",
            )
            if "startEpoch" in info:
                config.setdefault("startEpoch", info["startEpoch"])
        if on_poll:
            on_poll()
        response = self.request(
            "start",
            timeout=min(timeout, self.request_timeout),
            retries=1 if "startEpoch" in config else 0,
            **config,
        )
        if response.get("runId") is not None:
            self.run_id = response["runId"]
        return response

    def ui_view(
        self,
        view: str,
        *,
        focus_run_id: str | None = None,
        service_run_id: str | None = None,
        settling: bool = False,
    ) -> dict:
        fields = {
            "runId": self.run_id,
            "focusRunId": focus_run_id,
            "serviceRunId": service_run_id,
            "settling": settling,
        }
        if self.run_id is None:
            fields["startEpoch"] = self.info()["startEpoch"]
        return self.request(
            "ui.view",
            view=view,
            **fields,
        )

    def run_reset(
        self, *, timeout: float = 45, enable_spire_bridge: bool = False
    ) -> dict:
        deadline = time.monotonic() + timeout
        fields = {"runId": self.run_id, "enableSpireBridge": enable_spire_bridge}
        if self.run_id is None:
            fields["startEpoch"] = self.info()["startEpoch"]
        response = self.request(
            "run.reset", timeout=min(timeout, self.request_timeout), **fields
        )
        if response["hostPhase"] != "menu_ready":
            response = self._poll(
                lambda t: self.info(timeout=t),
                lambda info: info["hostPhase"] == "menu_ready",
                max(0, deadline - time.monotonic()),
                "persistent host reset",
                allow_start_failure=True,
            )
        self.run_id = None
        return response

    def observe(
        self,
        *,
        include_audit: bool = False,
        include_spire_frame: bool = False,
        spire_frame_contract: dict | None = None,
        timeout: float | None = None,
        ack_hud_seq: int | None = None,
        control_only: bool = False,
    ) -> dict:
        fields = {"controlOnly": True} if control_only else {}
        if include_spire_frame:
            fields["includeSpireFrame"] = True
            if spire_frame_contract is not None:
                fields["spireFrameContract"] = spire_frame_contract
        if ack_hud_seq is not None:
            fields["ackHudSeq"] = ack_hud_seq
            if self.run_id:
                fields["runId"] = self.run_id
        observation = self.request(
            "observe", timeout=timeout, includeAudit=include_audit, **fields
        )
        if observation.get("runId") is not None:
            self.run_id = observation["runId"]
        if self.on_ui_events and observation.get("uiEvents"):
            self.on_ui_events(observation["uiEvents"])
        return observation

    def hud_push(self, payload: dict, *, run_id: str | None = None) -> dict:
        return self.request(
            "hud.push",
            runId=run_id or self.run_id,
            launchId=self.ready.launch_id,
            payload=payload,
            timeout=0.5,
        )

    def hud_ack(self, seq: int) -> dict:
        fields = {"runId": self.run_id} if self.run_id else {}
        return self.request("hud.ack", seq=seq, **fields)

    def takeover_enter(self) -> dict:
        fields = {"runId": self.run_id} if self.run_id else {}
        return self.request("takeover.enter", **fields)

    def takeover_exit(self) -> dict:
        fields = {"runId": self.run_id} if self.run_id else {}
        return self.request("takeover.exit", **fields)

    def submit(
        self,
        observation: dict,
        action_seq: int,
        *,
        action: dict | None = None,
        selection: dict | None = None,
        timeout: float | None = None,
        retries: int = 1,
    ) -> dict:
        if (action is None) == (selection is None):
            raise ValueError("Submit exactly one action or selection")
        fields = dict(
            runId=observation["runId"],
            decisionSeq=observation["decisionSeq"],
            observationVersion=observation["observationVersion"],
            actionSeq=action_seq,
        )
        if action is not None:
            fields.update(actionId=action["actionId"], handle=action["handle"])
        else:
            fields["selection"] = selection
        return self.request("submit", timeout=timeout, retries=retries, **fields)

    def action_status(self, action_seq: int, *, timeout: float | None = None) -> dict:
        return self.request(
            "action.status", timeout=timeout, actionSeq=action_seq, runId=self.run_id
        )

    def speed_set(self, scale: float) -> dict:
        return self.request("speed.set", scale=scale, runId=self.run_id)

    def window_mode(
        self, mode: str, *, width: int | None = None, height: int | None = None
    ) -> dict:
        size = {
            key: value
            for key, value in (("width", width), ("height", height))
            if value is not None
        }
        return self.request("window.mode", mode=mode, **size)

    def run_abandon(self, *, timeout: float | None = None) -> dict:
        return self.request("run.abandon", runId=self.run_id, timeout=timeout)

    def quit(self) -> dict:
        return self.request("quit", timeout=2)

    def wait_for_decision_ready(
        self,
        *,
        include_audit: bool = False,
        include_spire_frame: bool = False,
        spire_frame_contract: dict | None = None,
        timeout: float = 45,
        after_decision_seq: int | None = None,
        on_poll: Callable[[], None] | None = None,
        allow_external_control: bool = False,
    ) -> dict:
        def probe(timeout):
            if on_poll:
                on_poll()
            return self.observe(
                include_audit=include_audit,
                timeout=timeout,
                include_spire_frame=include_spire_frame,
                spire_frame_contract=spire_frame_contract,
            )

        return self._poll(
            probe,
            lambda obs: (
                obs.get("terminal") is not None
                or obs.get("hostPhase") == "run_lost"
                or allow_external_control
                and obs.get("controlMode", "ai") != "ai"
                or (
                    obs["decisionReady"]
                    and (
                        after_decision_seq is None
                        or obs["decisionSeq"] > after_decision_seq
                    )
                )
            ),
            timeout,
            "a ready decision or terminal snapshot",
        )

    def wait_for_settlement(
        self,
        action_seq: int,
        *,
        timeout: float = 45,
        final: bool = False,
        on_poll: Callable[[], None] | None = None,
    ) -> dict:
        statuses = SETTLED - {"selection_opened"} if final else SETTLED

        def probe(timeout):
            if on_poll:
                on_poll()
            return self.action_status(action_seq, timeout=timeout)

        return self._poll(
            probe,
            lambda reply: reply["status"] in statuses,
            timeout,
            f"action {action_seq} settlement",
        )
