"""Yüklenen PDF'leri arka planda, sırayla aranabilir hale getirir."""

import logging
import sqlite3
from concurrent.futures import ThreadPoolExecutor

from . import arama, depo, pdf_oku

gunluk = logging.getLogger("uvicorn.error")

# Belgeler tek tek işlenir: 8 GB bellekte ikisini birden yapmak ikisini de yavaşlatır.
SIRA = ThreadPoolExecutor(max_workers=1)
TOPLU = 24  # modele tek seferde gönderilen parça sayısı


def siraya_al(belge_id, ad, sayfa_sayisi):
    SIRA.submit(isle, belge_id, ad, sayfa_sayisi)


def yarim_kalanlari_surdur():
    """Program kapanırken işlenmekte olan belgeler baştan işlenir."""
    for belge in depo.yarim_kalanlar():
        siraya_al(belge["id"], belge["ad"], belge["sayfa"])


def isle(belge_id, ad, sayfa_sayisi):
    try:
        depo.parcalari_sil(belge_id)
        bekleyen, metinsiz = [], 0
        for sayfa_no, parcalar in pdf_oku.sayfalari_oku(depo.pdf_yolu(belge_id)):
            metinsiz += not parcalar
            bekleyen += [(sayfa_no, parca) for parca in parcalar]
            if len(bekleyen) >= TOPLU or sayfa_no == sayfa_sayisi:
                if bekleyen:
                    vektorler = arama.parca_vektorleri(ad, [parca["metin"] for _, parca in bekleyen])
                    depo.parca_ekle(belge_id, bekleyen, vektorler)
                    bekleyen = []
                if not depo.belge_guncelle(belge_id, islenen=sayfa_no, metinsiz=metinsiz):
                    return  # kullanıcı bu arada belgeyi sildi
        if metinsiz == sayfa_sayisi:
            raise pdf_oku.PdfHatasi("metin_yok")
        depo.belge_guncelle(belge_id, durum="hazir")
    except pdf_oku.PdfHatasi as hata:
        depo.belge_guncelle(belge_id, durum="hata", hata=str(hata))
    except sqlite3.IntegrityError:
        pass  # parça eklenirken belge silinmiş
    except Exception:
        gunluk.exception("Belge işlenemedi: %s", belge_id)
        depo.belge_guncelle(belge_id, durum="hata", hata="islenemedi")
