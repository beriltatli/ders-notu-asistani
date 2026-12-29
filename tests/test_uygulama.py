"""Hızlı testler. Dil modeli çalışmaz, yerine kelime sayan basit bir taklit konur.

.venv/bin/python -m unittest discover tests
"""

import json
import sys
import tempfile
import time
import unittest
import zlib
from pathlib import Path
from unittest import mock

import numpy as np
import pymupdf

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from asistan import ayarlar

GECICI = tempfile.TemporaryDirectory()
ayarlar.VERI = Path(GECICI.name)  # gerçek "veri" klasörüne dokunulmaz; diğer modüllerden önce ayarlanmalı

from fastapi.testclient import TestClient

from asistan import arama, cevap, depo, pdf_oku, sunucu


def sahte_vektorler(metinler):
    dizi = np.full((len(metinler), 256), 1e-3, dtype=np.float32)
    for satir, metin in zip(dizi, metinler):
        for kelime in arama.kokler(metin.split("text: ")[-1].split("query: ")[-1]):
            satir[zlib.crc32(kelime.encode()) % 256] += 1
    return dizi / np.linalg.norm(dizi, axis=1, keepdims=True)


def pdf(*sayfalar, aci=0, sifre=None):
    belge = pymupdf.open()
    for metin in sayfalar:
        sayfa = belge.new_page()
        if metin:
            sayfa.insert_text((72, 100), metin)
        sayfa.set_rotation(aci)
    if sifre:
        return belge.tobytes(encryption=pymupdf.PDF_ENCRYPT_AES_256, user_pw=sifre, owner_pw=sifre)
    return belge.tobytes()


class SahteModel:
    """Notlara bakmadan hep aynı cevabı yazar."""

    yazi = ""

    async def chat(self, **_):
        async def akis():
            for harf in self.yazi:
                yield mock.Mock(message=mock.Mock(content=harf))

        return akis()


class Testler(unittest.TestCase):
    def setUp(self):
        mock.patch.object(arama, "vektorler", sahte_vektorler).start()
        mock.patch.object(cevap.ollama, "AsyncClient", SahteModel).start()
        self.addCleanup(mock.patch.stopall)
        self.ayse, self.can = self.ziyaretci(), self.ziyaretci()

    def ziyaretci(self):
        istemci = TestClient(sunucu.app)
        istemci.__enter__()
        self.addCleanup(istemci.__exit__, None, None, None)
        istemci.get("/")
        return istemci

    def yukle(self, istemci, veri, ad="not.pdf"):
        yanit = istemci.post("/api/belgeler", content=veri, headers={"X-Dosya-Adi": ad})
        self.assertEqual(yanit.status_code, 201, yanit.text)
        for _ in range(200):
            belge = next(b for b in istemci.get("/api/belgeler").json() if b["id"] == yanit.json()["id"])
            if belge["durum"] != "isleniyor":
                return belge
            time.sleep(0.02)
        self.fail("belge işlenmedi")

    def sor(self, istemci, soru, belgeler, yazi="", ana_not=1):
        async def notu(*_):
            return ana_not

        govde = {"soru": soru, "dil": "tr", "belgeler": belgeler}
        with mock.patch.object(SahteModel, "yazi", yazi), mock.patch.object(cevap, "cevabin_notu", notu):
            yanit = istemci.post("/api/sor", json=govde)
        return [json.loads(satir) for satir in yanit.text.splitlines()]

    def test_ziyaretciler_birbirinin_notunu_goremez(self):
        belge = self.yukle(self.ayse, pdf("Gizli not."))
        adres = f"/api/belgeler/{belge['id']}"
        self.assertEqual(self.can.get("/api/belgeler").json(), [])
        self.assertEqual(self.can.get(adres + "/dosya").status_code, 404)
        self.assertEqual(self.can.get(adres + "/sayfa/1").status_code, 404)
        self.assertEqual(self.can.delete(adres).status_code, 404)
        self.assertEqual(self.sor(self.can, "Gizli not ne?", [belge["id"]]), [{"tip": "hata", "kod": "belge_yok"}])
        self.assertEqual(self.ayse.get(adres + "/dosya").status_code, 200)

    def test_cerezsiz_istek_reddedilir(self):
        self.assertEqual(TestClient(sunucu.app).get("/api/belgeler").status_code, 401)

    def test_silinen_belgeden_iz_kalmaz(self):
        belge = self.yukle(self.ayse, pdf("Silinecek not."))
        self.assertTrue(depo.pdf_yolu(belge["id"]).exists())
        self.assertEqual(self.ayse.delete(f"/api/belgeler/{belge['id']}").status_code, 204)
        self.assertFalse(depo.pdf_yolu(belge["id"]).exists())
        with depo.baglanti() as bag:
            kalan = bag.execute("SELECT count(*) FROM parca WHERE belge_id = ?", (belge["id"],)).fetchone()[0]
        self.assertEqual(kalan, 0)

    def test_okunamayan_pdfler(self):
        for veri, sebep in [
            (b"pdf degil", "bozuk"),
            (b"", "bozuk"),
            (pdf("a")[:200], "bozuk"),
            (pdf("a", sifre="1234"), "sifreli"),
        ]:
            yanit = self.ayse.post("/api/belgeler", content=veri)
            self.assertEqual((yanit.status_code, yanit.json()["detail"]), (422, sebep))
        self.assertEqual(self.ayse.get("/api/belgeler").json(), [])
        self.assertEqual(list((ayarlar.VERI / "pdf").glob("*.yukleniyor")), [])

    def test_taranmis_pdf(self):
        belge = self.yukle(self.ayse, pdf("", ""))
        self.assertEqual((belge["durum"], belge["hata"]), ("hata", "metin_yok"))
        self.assertEqual(self.yukle(self.ayse, pdf("Metin var.", ""))["metinsiz"], 1)

    def test_isaretin_yeri_dondurulmus_sayfada_da_dogru(self):
        for aci in (0, 90, 180, 270):
            yol = ayarlar.VERI / "aci.pdf"
            yol.write_bytes(pdf("Entropi artar.", aci=aci))
            _, parcalar = next(pdf_oku.sayfalari_oku(yol))
            x0, y0, x1, y1 = parcalar[0]["cumleler"][0]["kutular"][0]
            resim = pymupdf.Pixmap(pdf_oku.sayfa_resmi(yol, 1))
            piksel = np.frombuffer(resim.samples, np.uint8).reshape(resim.height, resim.width, resim.n)[..., 0]
            ys, xs = np.nonzero(piksel < 128)
            orta = (xs.mean() / resim.width, ys.mean() / resim.height)
            self.assertTrue(x0 < orta[0] < x1 and y0 < orta[1] < y1, f"{aci} derece: yazı {orta}, kutu {x0, y0, x1, y1}")

    def test_cevap_dogru_sayfayi_gosterir(self):
        belge = self.yukle(self.ayse, pdf("Isi sicaktan soguga akar.", "Pompa suyu kazan basincina cikarir."))
        yazi = "Pompa suyu kazan basincina cikarir. Fransa futbol sampiyonu oldu galiba."
        son = self.sor(self.ayse, "Pompa ne yapar?", [belge["id"]], yazi)[-1]
        self.assertTrue(son["bulundu"])
        self.assertEqual([k["sayfa"] for k in son["kaynaklar"]], [2])
        ilk, uydurma = son["cevap"][0]
        self.assertEqual((ilk["kaynak"], ilk["supheli"]), (1, False))
        self.assertEqual((uydurma["kaynak"], uydurma["supheli"]), (None, True))

    def test_notlarda_yoksa_cevap_yazilmaz(self):
        belge = self.yukle(self.ayse, pdf("Isi sicaktan soguga akar."))
        olaylar = self.sor(self.ayse, "Stirling motoru nedir?", [belge["id"]], "Uydurma cevap.", ana_not=0)
        self.assertNotIn("metin", [o["tip"] for o in olaylar])
        self.assertFalse(olaylar[-1]["bulundu"])

    def test_sayfa_ustu_yazisi_yakin_yer_sayilmaz(self):
        ust = "Motor Ders Notlari."
        belge = self.yukle(self.ayse, pdf(ust + " Isi sicaktan soguga akar.", ust + " Pompa suyu basar."))
        son = self.sor(self.ayse, "Motor notlari nedir?", [belge["id"]], ana_not=0)[-1]
        self.assertEqual({k["alinti"] for k in son["kaynaklar"]}, {"Isi sicaktan soguga akar.", "Pompa suyu basar."})

    def test_takilan_model_kesilir(self):
        belge = self.yukle(self.ayse, pdf("Isi akar."))
        olaylar = self.sor(self.ayse, "Isi ne yapar?", [belge["id"]], "Isi akar. " + "bir daha " * 500)
        self.assertLess(len(olaylar), 100)
        self.assertEqual([c["metin"] for c in olaylar[-1]["cevap"][0]], ["Isi akar."])

    def test_basliklar(self):
        belge = pymupdf.open()
        for baslik in ("1. Entropi", "2. Enerji"):
            sayfa = belge.new_page()
            sayfa.insert_text((72, 80), baslik, fontsize=20)
            sayfa.insert_text((72, 120), "Bu sayfanin govde yazisi biraz daha uzundur.", fontsize=11)
        kimlik = self.yukle(self.ayse, belge.tobytes())["id"]
        adres = f"/api/belgeler/{kimlik}/basliklar"
        self.assertEqual(self.ayse.get(adres).json(), [{"baslik": "Entropi", "sayfa": 1}, {"baslik": "Enerji", "sayfa": 2}])
        self.assertEqual(self.can.get(adres).status_code, 404)

    def test_dosya_adi_klasor_disina_cikamaz(self):
        self.assertEqual(sunucu.dosya_adi("..%2F..%2Fetc%2Fnot.pdf"), "not.pdf")
        self.assertEqual(sunucu.dosya_adi("Isı%20Transferi.pdf"), "Isı Transferi.pdf")


if __name__ == "__main__":
    unittest.main()
