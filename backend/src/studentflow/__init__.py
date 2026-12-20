"""StudentFlow: process mining for SAP student exercises."""

__version__ = "1.0.0"


def main() -> None:
    import os

    import uvicorn

    uvicorn.run(
        "studentflow.app:app",
        host=os.environ.get("SF_HOST", "127.0.0.1"),
        port=int(os.environ.get("SF_PORT", "8000")),
        reload=bool(os.environ.get("SF_RELOAD")),
    )
