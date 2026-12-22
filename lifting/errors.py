from __future__ import annotations


class BuildFail(Exception):
    def __init__(self, reason: str, detail: str = "") -> None:
        super().__init__(reason + (": " + detail if detail else ""))
        self.reason = reason
        self.detail = detail


class AssembleError(Exception):
    def __init__(self, stage: str, detail: str = "") -> None:
        super().__init__(stage + (": " + detail if detail else ""))
        self.stage = stage
        self.detail = detail


class LiftError(Exception):
    pass


class FailReason:
    LIVENESS_CAP = "LIVENESS_CAP"
    CALL_CROSSING_PRESSURE = "CALL_CROSSING_PRESSURE"
    LOOP_NESTING = "LOOP_NESTING"
