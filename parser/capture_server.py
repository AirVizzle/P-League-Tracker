import base64
import hashlib
import json
from datetime import datetime
from pathlib import Path
from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
import uvicorn

app = FastAPI()

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["POST", "OPTIONS"],
    allow_headers=["*"],
)

RAW_DIR = Path(__file__).resolve().parent.parent / "raw_replays"
RAW_DIR.mkdir(parents=True, exist_ok=True)

ASSET_HEADERS = (
    b"\x89PNG",
    b"\xff\xd8\xff",
    b"RIFF",
    b"OggS",
    b"PK\x03\x04",
    b"\x1f\x8b",
    b"wOF2",
)


@app.post("/capture")
async def capture_packet(request: Request):
    payload = await request.json()
    b64_data = payload.get("data", "")
    paipu_url = payload.get("url", "")
    raw_bytes = base64.b64decode(b64_data)

    if len(raw_bytes) < 5000:
        return {"status": "ignored_small_packet", "bytes": len(raw_bytes)}

    if raw_bytes.startswith(ASSET_HEADERS) or raw_bytes.lstrip()[:1] in (b"{", b"[", b"<"):
        return {"status": "ignored_asset", "bytes": len(raw_bytes)}

    # Only save actual game replay payloads
    if not any(sig in raw_bytes for sig in (b"GameDetailRecords", b"RecordNewRound", b"RecordDiscardTile")):
        return {"status": "ignored_non_replay", "bytes": len(raw_bytes)}

    uuid_part = "unknown"
    if "paipu=" in paipu_url:
        uuid_part = paipu_url.split("paipu=")[1].split("&")[0].split("_")[0]

    short_hash = hashlib.sha256(raw_bytes).hexdigest()[:10]
    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    base_name = f"replay_{uuid_part}_{timestamp}_{short_hash}"

    out_file = RAW_DIR / f"{base_name}.bin"
    if out_file.exists():
        return {"status": "duplicate_skipped", "file": out_file.name}

    out_file.write_bytes(raw_bytes)
    meta_file = RAW_DIR / f"{base_name}.meta.json"
    meta_file.write_text(
        json.dumps({"url": paipu_url, "captured_at": timestamp, "bytes": len(raw_bytes)}, indent=2)
    )

    print(f"[CAPTURED] {out_file.name} ({len(raw_bytes):,} bytes) | source={paipu_url[:80]}")
    return {"status": "saved", "file": out_file.name}


if __name__ == "__main__":
    print(f"Listening for Mahjong Soul replays... Saving to: {RAW_DIR}")
    uvicorn.run(app, host="127.0.0.1", port=8765)
