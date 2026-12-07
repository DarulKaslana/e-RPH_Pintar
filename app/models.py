from __future__ import annotations

from datetime import date
from typing import Literal
from pydantic import BaseModel, Field


ModeType = Literal["offline", "ilmu"]


class DSKPChunk(BaseModel):
    id: str
    kurikulum: str  # KSSM | KSSR
    subjek: str
    tingkatan_tahun: str
    tema: str
    tajuk: str
    sk_kod: str
    sk_teks: str
    sp_kod: str
    sp_teks: str
    tp_panduan: list[str] = Field(default_factory=list)
    kbat_cadangan: str = ""
    emk_cadangan: list[str] = Field(default_factory=list)
    score: float = 0.0


class RPHGenerateRequest(BaseModel):
    subjek: str = Field(..., examples=["Sains"])
    tingkatan_tahun: str = Field(..., examples=["Tahun 5"])
    kelas: str = Field(default="5 Ibnu Sina", examples=["5 Ibnu Sina"])
    hari: str | None = Field(default=None, examples=["Selasa"])
    tarikh: str = Field(default_factory=lambda: date.today().isoformat())
    masa: str = Field(default="08:00 - 09:00")
    bil_murid: int = Field(default=30, ge=1, le=60)
    kehadiran_hadir: int | None = Field(default=None, ge=0, le=60)
    sp_kod: str | None = Field(default=None, examples=["1.2.1"])
    topik_fokus: str = Field(default="Ketumpatan")
    mode: ModeType = "offline"
    catatan_tambahan: str = ""


class AktivitiPdP(BaseModel):
    permulaan: list[str]
    perkembangan: list[str]
    penutup: list[str]


class PBDRecord(BaseModel):
    tp1_tp2: int = 0
    tp3_tp4: int = 0
    tp5_tp6: int = 0
    catatan: str = ""


class BorangRPH(BaseModel):
    id: str
    mode_dijana: str
    engine: str
    subjek: str
    tingkatan_tahun: str
    kelas: str
    hari: str = "Rabu"
    tarikh: str
    masa: str
    bil_murid: int
    kehadiran_hadir: int | None = None
    tema: str
    tajuk: str
    sk_kod: str
    sk_teks: str
    sp_kod: str
    sp_teks: str
    objektif_pembelajaran: list[str]
    kriteria_kejayaan: list[str]
    aktiviti_pdp: AktivitiPdP
    bbm: list[str]
    emk: list[str]
    kbat: list[str]
    nilai_murni: list[str]
    mod_pembelajaran: list[str] = Field(default_factory=lambda: ["Perbincangan", "KBAT"])
    pak21_6k: list[str] = Field(default_factory=lambda: ["Komunikasi", "Karakter"])
    strategi_pak21: list[str] = Field(
        default_factory=lambda: ["Pembelajaran berpusatkan murid", "Think-Pair-Share"]
    )
    penilaian_jenis: list[str] = Field(default_factory=lambda: ["PBD (Pemerhatian)"])
    pentaksiran_pbd: PBDRecord
    refleksi: str
    dskp_sources: list[str] = Field(default_factory=list)


class PDPAMatch(BaseModel):
    token: str
    entity_type: str  # MURID | MYKID | KELAS | TEL | EMEL
    original: str
    start: int
    end: int


class SanitizeRequest(BaseModel):
    text: str
    session_id: str | None = None


class SanitizeResponse(BaseModel):
    session_id: str
    original_text: str
    sanitized_text: str
    matches: list[PDPAMatch]
    pii_count: int
    pdpa_compliant: bool = True


class VoiceTranscribeResponse(BaseModel):
    transcript: str
    sanitized_transcript: str
    matches: list[PDPAMatch]
    session_id: str
    engine: str
    duration_seconds: float | None = None


class IlmuRefineRequest(BaseModel):
    sanitized_reflection: str
    subjek: str = "Sains"
    tingkatan_tahun: str = "Tahun 5"
    tajuk: str = "Elektrik"
    sk_kod: str = "5.1"
    sp_kod: str = "5.1.1"
    session_id: str | None = None
    allow_cloud: bool = True
    bil_murid_pemulihan: int = 5


class WorksheetQuestion(BaseModel):
    no: int
    jenis: str  # Pemulihan | Pengukuhan | Pengayaan
    soalan: str
    panduan_guru: str


class IlmuRefineResponse(BaseModel):
    engine: str
    cloud_used: bool
    pdpa_verified_clean: bool
    sanitized_input_sent: str
    refleksi_rasmi_guru_besar: str
    refleksi_tempatan_nyah_token: str | None = None
    cadangan_pbd: str
    latihan_pemulihan: list[WorksheetQuestion]
    latihan_pengukuhan: list[WorksheetQuestion]
    latihan_pengayaan: list[WorksheetQuestion]
