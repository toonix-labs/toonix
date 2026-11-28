"""`python -m toonix.gpu_check`: exit 0 when ONNX Runtime can really run a model on the NVIDIA GPU."""
from __future__ import annotations

import sys


def main() -> int:
    try:
        import onnxruntime as ort
    except ImportError:
        print("onnxruntime is not installed")
        return 2
    if "CUDAExecutionProvider" not in ort.get_available_providers():
        print(f"onnxruntime {ort.__version__}: CUDA provider not available (CPU build)")
        return 1
    preload = getattr(ort, "preload_dlls", None)
    if callable(preload):
        try:
            preload()
        except Exception as exc:
            print(f"preload_dlls failed: {exc}")
    model = _identity_model()
    try:
        session = ort.InferenceSession(model, providers=["CUDAExecutionProvider", "CPUExecutionProvider"])
        if "CUDAExecutionProvider" not in session.get_providers():
            print("CUDA provider could not be initialised (driver/CUDA libraries missing or too old)")
            return 1
        import numpy as np
        session.run(None, {"x": np.ones((1, 4), np.float32)})
    except Exception as exc:
        print(f"CUDA session failed: {exc}")
        return 1
    print(f"NVIDIA GPU ready (onnxruntime-gpu {ort.__version__})")
    return 0


def _identity_model() -> bytes:
    """A minimal ONNX graph (y = x + x) serialised by hand, so the check needs no extra packages."""
    def varint(value: int) -> bytes:
        out = bytearray()
        while True:
            byte = value & 0x7F
            value >>= 7
            out.append(byte | (0x80 if value else 0))
            if not value:
                return bytes(out)

    def field(number: int, wire: int, payload: bytes | int) -> bytes:
        key = varint((number << 3) | wire)
        if wire == 0:
            return key + varint(payload)  # type: ignore[arg-type]
        return key + varint(len(payload)) + payload  # type: ignore[arg-type]

    def value_info(name: str) -> bytes:
        dims = field(1, 2, field(1, 0, 1)) + field(1, 2, field(1, 0, 4))      # dim_value 1, 4
        tensor_type = field(1, 0, 1) + field(2, 2, dims)                        # FLOAT, shape
        return field(1, 2, name.encode()) + field(2, 2, field(1, 2, tensor_type))

    node = field(1, 2, b"x") + field(1, 2, b"x") + field(2, 2, b"y") + field(4, 2, b"Add")
    graph = field(1, 2, node) + field(2, 2, b"g") + field(11, 2, value_info("x")) + field(12, 2, value_info("y"))
    opset = field(2, 0, 13)
    return field(1, 0, 8) + field(7, 2, graph) + field(8, 2, opset)


if __name__ == "__main__":
    sys.exit(main())
