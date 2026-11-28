"""Typed errors. Everything the API returns to clients derives from ToonixError."""
from __future__ import annotations


class ToonixError(Exception):
    code = "internal_error"
    status = 500

    def __init__(self, message: str, *, details: dict | None = None):
        super().__init__(message)
        self.message = message
        self.details = details or {}


class InvalidImageError(ToonixError):
    code, status = "invalid_image", 400


class InvalidMaskError(ToonixError):
    code, status = "invalid_mask", 400


class InvalidOptionsError(ToonixError):
    code, status = "invalid_options", 422


class PayloadTooLargeError(ToonixError):
    code, status = "payload_too_large", 413


class ModelUnavailableError(ToonixError):
    code, status = "model_unavailable", 503


class DetectionError(ToonixError):
    code, status = "detection_failed", 500


class InpaintError(ToonixError):
    code, status = "inpaint_failed", 500


class JobNotFoundError(ToonixError):
    code, status = "job_not_found", 404


class JobNotReadyError(ToonixError):
    code, status = "job_not_ready", 409


class QueueFullError(ToonixError):
    code, status = "queue_full", 429


class CancelledError(ToonixError):
    code, status = "cancelled", 409


class ConflictError(ToonixError):
    code, status = "conflict", 409
