from __future__ import annotations

from contextlib import asynccontextmanager
import tempfile
import threading
from pathlib import Path

from fastapi import FastAPI, File, Form, HTTPException, UploadFile
from fastapi.responses import FileResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from app.config import settings
from app.models import (
    BorangRPH,
    DSKPChunk,
    IlmuRefineRequest,
    IlmuRefineResponse,
    RPHGenerateRequest,
    SanitizeRequest,
    SanitizeResponse,
    VoiceTranscribeResponse,
)
from app.services.dskp_rag import DSKPRAGStore
from app.services.exporter import export_rph_docx, export_rph_pdf
from app.services.ilmu_client import refine_with_ilmu
from app.services.local_llm import check_ollama_status, generate_rph_local
from app.services.pdpa_sanitizer import PDPASanitizer
from app.services.rph_history import RPHHistoryStore
from app.services.whisper_stt import is_faster_whisper_available, transcribe_audio_local

BASE_DIR = Path(__file__).resolve().parents[1]
STATIC_DIR = BASE_DIR / "static"

rag_store = DSKPRAGStore()
pdpa_sanitizer = PDPASanitizer()
rph_history = RPHHistoryStore()


@asynccontextmanager
async def lifespan(_app: FastAPI):
    threading.Thread(
        target=lambda: DSKPRAGStore(auto_sync=True), daemon=True, name="textbook-sync"
    ).start()
    yield


app = FastAPI(title=settings.app_name, version=settings.app_version, lifespan=lifespan)
app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")


class ExportPayload(BaseModel):
    rph: BorangRPH
    ilmu_result: IlmuRefineResponse | None = None


@app.get("/")
async def serve_index() -> FileResponse:
    return FileResponse(
        STATIC_DIR / "index.html",
        headers={"Cache-Control": "no-store"},
    )


@app.get("/api/health")
async def health() -> dict:
    ollama = await check_ollama_status()
    return {
        "status": "ok",
        "app": settings.app_name,
        "version": settings.app_version,
        "ollama": ollama,
        "whisper_available": is_faster_whisper_available(),
        "whisper_model": f"{settings.whisper_model} ({settings.whisper_compute_type})",
        "dskp_chunks_indexed": rag_store.count(),
        "textbook_chunks_indexed": rag_store.textbook_count(),
        "ilmu_configured": bool(settings.ilmu_api_key.strip()),
        "ilmu_model": settings.ilmu_model,
    }


@app.get("/api/dskp/sk-options")
async def list_sk_options(subjek: str, tingkatan_tahun: str) -> list[dict]:
    chunks = rag_store.list_chunks(subjek=subjek, tingkatan_tahun=tingkatan_tahun)
    seen: set[str] = set()
    options: list[dict] = []
    for c in chunks:
        if c.sk_kod in seen:
            continue
        seen.add(c.sk_kod)
        label = c.sk_teks
        if label.startswith("Standard Kandungan "):
            label = c.sp_teks[:75] + ("..." if len(c.sp_teks) > 75 else "")
        options.append({"sk_kod": c.sk_kod, "label": label, "tajuk": c.tajuk})
    return options


@app.get("/api/dskp", response_model=list[DSKPChunk])
async def list_dskp(
    q: str | None = None,
    subjek: str | None = None,
    tingkatan_tahun: str | None = None,
    sp_kod: str | None = None,
) -> list[DSKPChunk]:
    if q or sp_kod:
        return rag_store.search(
            query=q or sp_kod or "",
            subjek=subjek,
            tingkatan_tahun=tingkatan_tahun,
            sp_kod=sp_kod,
            top_k=5,
        )
    return rag_store.list_chunks(subjek=subjek, tingkatan_tahun=tingkatan_tahun)


@app.post("/api/dskp/ingest-pdf")
async def ingest_dskp_pdf(
    file: UploadFile = File(...),
    subjek: str = Form("Sains"),
    tingkatan_tahun: str = Form("Tingkatan 2"),
    kurikulum: str = Form("KSSM"),
) -> dict:
    if not file.filename or not file.filename.lower().endswith(".pdf"):
        raise HTTPException(status_code=400, detail="Sila muat naik fail PDF DSKP KPM yang sah.")
    with tempfile.NamedTemporaryFile(suffix=".pdf", delete=False) as tmp:
        tmp.write(await file.read())
        tmp_path = Path(tmp.name)
    try:
        added = rag_store.ingest_pdf(tmp_path, subjek=subjek, tingkatan_tahun=tingkatan_tahun, kurikulum=kurikulum)
    finally:
        tmp_path.unlink(missing_ok=True)
    return {"ingested_chunks": added, "total_chunks": rag_store.count()}


@app.post("/api/textbook/ingest-pdf")
async def ingest_textbook_pdf(
    file: UploadFile = File(...),
    subjek: str = Form("Sains"),
    tingkatan_tahun: str = Form("Tingkatan 2"),
) -> dict:
    if not file.filename or not file.filename.lower().endswith(".pdf"):
        raise HTTPException(status_code=400, detail="Sila muat naik fail PDF Buku Teks KPM yang sah.")
    with tempfile.NamedTemporaryFile(suffix=".pdf", delete=False) as tmp:
        tmp.write(await file.read())
        tmp_path = Path(tmp.name)
    try:
        added = rag_store.ingest_textbook_pdf(
            tmp_path, subjek=subjek, tingkatan_tahun=tingkatan_tahun, source_name=file.filename
        )
    finally:
        tmp_path.unlink(missing_ok=True)
    return {"ingested_chunks": added, "total_textbook_chunks": rag_store.textbook_count()}


@app.post("/api/rph/generate", response_model=BorangRPH)
async def generate_rph(req: RPHGenerateRequest) -> BorangRPH:
    query = f"{req.subjek} {req.tingkatan_tahun} {req.topik_fokus} {req.sp_kod or ''}".strip()
    chunks = rag_store.search(
        query=query,
        subjek=req.subjek,
        tingkatan_tahun=req.tingkatan_tahun,
        sp_kod=req.sp_kod,
        top_k=3,
    )
    if not chunks:
        raise HTTPException(status_code=404, detail="Tiada padanan DSKP ditemui dalam indeks tempatan.")
    chunks[0] = rag_store.expand_sk_to_all_sps(chunks[0], req.sp_kod)
    textbook_chunks = rag_store.search_textbook(
        query=query,
        subjek=req.subjek,
        tingkatan_tahun=req.tingkatan_tahun,
        top_k=2,
    )
    rph = await generate_rph_local(req, chunks, textbook_chunks=textbook_chunks)
    rph_history.save(rph)
    return rph


@app.get("/api/rph/history")
async def list_rph_history(limit: int = 20) -> list[dict]:
    return rph_history.list_recent(limit=limit)


@app.get("/api/rph/{rph_id}", response_model=BorangRPH)
async def get_rph_by_id(rph_id: str) -> BorangRPH:
    record = rph_history.get(rph_id)
    if not record:
        raise HTTPException(status_code=404, detail="Rekod RPH tidak ditemui.")
    return record


@app.delete("/api/rph/{rph_id}")
async def delete_rph_by_id(rph_id: str) -> dict:
    deleted = rph_history.delete(rph_id)
    if not deleted:
        raise HTTPException(status_code=404, detail="Rekod RPH tidak ditemui.")
    return {"deleted": True, "id": rph_id}


@app.post("/api/pdpa/sanitize", response_model=SanitizeResponse)
async def sanitize_text(req: SanitizeRequest) -> SanitizeResponse:
    return pdpa_sanitizer.sanitize(req.text, session_id=req.session_id)


@app.post("/api/voice/transcribe", response_model=VoiceTranscribeResponse)
async def transcribe_voice(
    audio: UploadFile | None = File(default=None),
    demo_text: str | None = Form(default=None),
    session_id: str | None = Form(default=None),
) -> VoiceTranscribeResponse:
    tmp_path: Path | None = None
    try:
        if audio is not None:
            suffix = Path(audio.filename or "clip.webm").suffix or ".webm"
            with tempfile.NamedTemporaryFile(suffix=suffix, delete=False) as tmp:
                tmp.write(await audio.read())
                tmp_path = Path(tmp.name)

        transcript, engine, duration = transcribe_audio_local(tmp_path, demo_fallback_text=demo_text)
        sanitized = pdpa_sanitizer.sanitize(transcript, session_id=session_id)
        return VoiceTranscribeResponse(
            transcript=transcript,
            sanitized_transcript=sanitized.sanitized_text,
            matches=sanitized.matches,
            session_id=sanitized.session_id,
            engine=engine,
            duration_seconds=duration,
        )
    finally:
        if tmp_path is not None:
            tmp_path.unlink(missing_ok=True)


@app.post("/api/ilmu/refine", response_model=IlmuRefineResponse)
async def ilmu_refine(req: IlmuRefineRequest) -> IlmuRefineResponse:
    try:
        return await refine_with_ilmu(req, pdpa_sanitizer)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"Ralat sambungan ILMU: {exc}") from exc


@app.post("/api/export/docx")
async def export_docx(payload: ExportPayload) -> Response:
    data = export_rph_docx(payload.rph, payload.ilmu_result)
    filename = f"RPH_{payload.rph.subjek}_{payload.rph.sp_kod}.docx".replace(" ", "_")
    return Response(
        content=data,
        media_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@app.post("/api/export/pdf")
async def export_pdf(payload: ExportPayload) -> Response:
    data = export_rph_pdf(payload.rph, payload.ilmu_result)
    filename = f"RPH_{payload.rph.subjek}_{payload.rph.sp_kod}.pdf".replace(" ", "_")
    return Response(
        content=data,
        media_type="application/pdf",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )
