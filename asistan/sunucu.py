"""Web sunucusu: ekranı ve ekranın kullandığı /api adreslerini sunar."""

import json
import re
import secrets
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Annotated, Literal
from urllib.parse import unquote

from fastapi import Depends, FastAPI, HTTPException, Request, Response
from fastapi.responses import FileResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
from starlette.concurrency import run_in_threadpool

from . import cevap, depo, isleyici, pdf_oku
from .ayarlar import EN_BUYUK_PDF_MB, EN_COK_BELGE, EN_COK_SAYFA, VERI

ARAYUZ = Path(__file__).resolve().parent.parent / "arayuz"
BIR_YIL = 365 * 24 * 60 * 60


@asynccontextmanager
async def yasam(_app):
    depo.kur()
    isleyici.yarim_kalanlari_surdur()
    yield


app = FastAPI(lifespan=yasam, docs_url=None, redoc_url=None, openapi_url=None)
app.mount("/statik", StaticFiles(directory=ARAYUZ), name="statik")


# --- Oturum: kimlik istemeden, her tarayıcıya rastgele bir numara


def gecerli_mi(kimlik):
    return bool(re.fullmatch(r"[0-9a-f]{32}", kimlik))


@app.get("/")
def ana_sayfa(istek: Request):
    yanit = FileResponse(ARAYUZ / "index.html", headers={"Cache-Control": "no-cache"})
    if not gecerli_mi(istek.cookies.get("oturum", "")):
        yanit.set_cookie("oturum", secrets.token_hex(16), max_age=BIR_YIL, httponly=True, samesite="lax")
    return yanit


def oturum_al(istek: Request) -> str:
    kimlik = istek.cookies.get("oturum", "")
    if not gecerli_mi(kimlik):
        raise HTTPException(401, "oturum_yok")
    return kimlik


Oturum = Annotated[str, Depends(oturum_al)]


def belge_al(belge_id: str, oturum: Oturum) -> dict:
    belge = depo.belge(oturum, belge_id)
    if belge is None:
        raise HTTPException(404, "belge_yok")
    return belge


Belge = Annotated[dict, Depends(belge_al)]


# --- Notlar


@app.get("/api/belgeler")
def belgeleri_listele(oturum: Oturum):
    return depo.belgeler(oturum)


@app.post("/api/belgeler", status_code=201)
async def belge_yukle(istek: Request, oturum: Oturum):
    if len(depo.belgeler(oturum)) >= EN_COK_BELGE:
        raise HTTPException(409, "cok_belge")
    ad = dosya_adi(istek.headers.get("x-dosya-adi", ""))
    gecici = VERI / "pdf" / f"{secrets.token_hex(16)}.yukleniyor"
    try:
        boyut = 0
        with gecici.open("wb") as dosya:
            async for blok in istek.stream():
                boyut += len(blok)
                if boyut > EN_BUYUK_PDF_MB * 1024 * 1024:
                    raise HTTPException(413, "buyuk")
                dosya.write(blok)
        try:
            sayfa_sayisi = await run_in_threadpool(pdf_oku.sayfa_sayisi, gecici)
        except pdf_oku.PdfHatasi as hata:
            raise HTTPException(422, str(hata))
        if sayfa_sayisi > EN_COK_SAYFA:
            raise HTTPException(413, "cok_sayfa")
        belge_id = depo.belge_ekle(oturum, ad, sayfa_sayisi)
        gecici.replace(depo.pdf_yolu(belge_id))
    finally:
        gecici.unlink(missing_ok=True)
    isleyici.siraya_al(belge_id, ad, sayfa_sayisi)
    return depo.belge(oturum, belge_id)


def dosya_adi(ham):
    ad = re.sub(r"[\x00-\x1f\x7f]", "", unquote(ham)).replace("\\", "/").split("/")[-1].strip()
    return ad[:150] or "belge.pdf"


@app.delete("/api/belgeler/{belge_id}", status_code=204)
def belge_sil(belge: Belge, oturum: Oturum):
    depo.belge_sil(oturum, belge["id"])


@app.get("/api/belgeler/{belge_id}/sayfa/{sayfa_no}")
def sayfa_goster(belge: Belge, sayfa_no: int, kucuk: bool = False):
    if not 1 <= sayfa_no <= belge["sayfa"]:
        raise HTTPException(404, "sayfa_yok")
    resim = pdf_oku.sayfa_resmi(depo.pdf_yolu(belge["id"]), sayfa_no, 320 if kucuk else 1200)
    return Response(resim, media_type="image/png", headers={"Cache-Control": "private, max-age=86400"})


@app.get("/api/belgeler/{belge_id}/basliklar")
def basliklari_ver(belge: Belge):
    return pdf_oku.basliklar(depo.pdf_yolu(belge["id"]))


@app.get("/api/belgeler/{belge_id}/dosya")
def dosyayi_ac(belge: Belge):
    yol = depo.pdf_yolu(belge["id"])
    return FileResponse(yol, media_type="application/pdf", filename=belge["ad"], content_disposition_type="inline")


# --- Soru


class Tur(BaseModel):
    soru: str = Field(max_length=1000)
    cevap: str = Field(max_length=8000)


class Soru(BaseModel):
    soru: str = Field(min_length=1, max_length=1000)
    dil: Literal["tr", "en", "hi"]
    belgeler: list[str] = Field(max_length=EN_COK_BELGE)
    gecmis: list[Tur] = Field(default=[], max_length=2)


@app.post("/api/sor")
async def sor(govde: Soru, oturum: Oturum):
    """Cevap hazırlandıkça her satırı ayrı bir JSON olarak gönderir."""

    async def satirlar():
        async for olay in cevap.cevapla(oturum, govde.soru, govde.dil, govde.belgeler, govde.gecmis):
            yield json.dumps(olay, ensure_ascii=False) + "\n"

    return StreamingResponse(satirlar(), media_type="application/x-ndjson")
