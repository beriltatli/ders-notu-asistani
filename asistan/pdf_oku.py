"""PDF'i sayfa sayfa okur ve aranabilir parçalara böler.

Her parça tek bir sayfadan gelir, böylece cevabın hangi sayfaya dayandığı hep bellidir.
Parçanın cümleleri sayfadaki yerleriyle birlikte saklanır; ekranda kaynağın üstünü
fosforlu kalemle çizebilmemiz bu sayede.
"""

import re
import threading
import unicodedata
from collections import Counter
from typing import NamedTuple

import pymupdf

pymupdf.TOOLS.mupdf_display_errors(False)

# MuPDF aynı anda birden fazla iş parçacığından çağrılamaz, her kullanım bu kilidi alır.
KILIT = threading.Lock()

PARCA_BOYU = 900  # bir parçanın yaklaşık karakter sayısı
BINDIRME = 200  # bundan kısa olan son cümle, sonraki parçanın başında tekrarlanır
# Tek başına konu olmayan başlıklar: "Örnek", "Example 3:", "उदाहरण 2" gibi
BOS_BASLIK = re.compile(r"(örnek|örnekler|çözüm|soru|sorular|içindekiler|kaynakça|example|examples|solution|exercises?|contents|references|उदाहरण|हल|प्रश्न|cevap|answer|[\s\d.:–-])+$", re.I)
BASLIK_SAYFASI = 60  # örnek sorular için başlık aranan ilk sayfalar
EN_UZUN_CUMLE = 60  # kelime; tablo ve kod gibi noktasız metinler buradan bölünür

# Bazı PDF'lerde Hintçe işaretler çift geliyor: "व्यााख्यान" yerine "व्याख्यान" olmalı.
CIFT_ISARET = re.compile(r"([\u0900-\u0903\u093a-\u094f\u0955-\u0957\u0962\u0963])\1+")
CUMLE_SONU = re.compile(r"[.!?…।॥][\"'”’»)\]]*$")
CUMLE_SONU_DEGIL = re.compile(
    r"^[(\[]?(\d+(\.\d+)*|[a-zA-ZçğıöşüÇĞİÖŞÜ]|örn|bkz|şek|dr|prof|fig|eq|no|vs|e\.g|i\.e)\.$", re.I
)


class PdfHatasi(Exception):
    """Kullanıcıya gösterilecek sebep: 'sifreli', 'bozuk' veya 'metin_yok'."""


class Kelime(NamedTuple):
    metin: str
    kutu: tuple  # sol, üst, sağ, alt
    blok: int
    satir: int


def pdf_ac(yol):
    try:
        belge = pymupdf.open(yol, filetype="pdf")
    except Exception:
        raise PdfHatasi("bozuk")
    if belge.needs_pass:
        raise PdfHatasi("sifreli")
    if len(belge) == 0:
        raise PdfHatasi("bozuk")
    return belge


def sayfa_sayisi(yol):
    with KILIT, pdf_ac(yol) as belge:
        return len(belge)


def sayfalari_oku(yol):
    """Her sayfa için (sayfa_no, parçalar) üretir.

    Kilit sayfa aralarında bırakılır; uzun bir belge işlenirken başkaları da sayfa açabilir.
    """
    with KILIT:
        belge = pdf_ac(yol)
        sayfa_sayisi = len(belge)
    try:
        for sayfa_no in range(1, sayfa_sayisi + 1):
            with KILIT:
                kelimeler = kelimeleri_oku(belge[sayfa_no - 1])
            yield sayfa_no, parcala(cumlelere_bol(kelimeler))
    finally:
        with KILIT:
            belge.close()


def kelimeleri_oku(sayfa):
    """Sayfadaki kelimeler ve yerleri. Yerler 0-1 arasıdır, resmin boyundan bağımsızdır."""
    genislik, yukseklik = sayfa.rect.width, sayfa.rect.height
    bayraklar = pymupdf.TEXTFLAGS_WORDS & ~pymupdf.TEXT_PRESERVE_LIGATURES
    kelimeler = []
    for x0, y0, x1, y1, metin, blok, satir, _ in sayfa.get_text("words", flags=bayraklar):
        if metin := temizle(metin):
            # Yerler sayfa döndürülmemiş gibi gelir, ekrandaki haline çevrilir.
            x0, y0, x1, y1 = pymupdf.Rect(x0, y0, x1, y1) * sayfa.rotation_matrix
            kutu = (x0 / genislik, y0 / yukseklik, x1 / genislik, y1 / yukseklik)
            kelimeler.append(Kelime(metin, kutu, blok, satir))
    return kelimeler


def basliklar(yol, en_cok=4):
    """Nota yayılmış birkaç konu başlığı. Başlık: sayfada gövde yazısından belirgin büyük ilk satır."""
    sayfalar, boylar = [], Counter()
    with KILIT, pdf_ac(yol) as belge:
        for sayfa in belge.pages(0, min(len(belge), BASLIK_SAYFASI)):
            satirlar = []
            for blok in sayfa.get_text("dict", flags=pymupdf.TEXTFLAGS_TEXT)["blocks"]:
                for satir in blok.get("lines", []):
                    metin = temizle("".join(p["text"] for p in satir["spans"]))
                    boy = max((p["size"] for p in satir["spans"]), default=0)
                    satirlar.append((boy, metin))
                    boylar[round(boy)] += len(metin)
            sayfalar.append(satirlar)
    if not boylar:
        return []
    govde = boylar.most_common(1)[0][0]
    bulunan = {}
    for sayfa_no, satirlar in enumerate(sayfalar, 1):
        for boy, metin in satirlar:
            baslik = re.sub(r"^[\W_]*(\d+(\.\d+)*[.)]?\s+)?", "", metin)
            if boy >= 1.2 * govde and 3 <= len(baslik) <= 60 and any(h.isalpha() for h in baslik) and not BOS_BASLIK.match(baslik):
                bulunan.setdefault(baslik, sayfa_no)
                break
    bulunan = [{"baslik": baslik, "sayfa": sayfa_no} for baslik, sayfa_no in bulunan.items()]
    if len(bulunan) > en_cok:
        bulunan = [b for b in bulunan if b["sayfa"] > 1]  # ilk sayfa çoğunlukla kapaktır
    adim = max(1, len(bulunan) / en_cok)
    return [bulunan[int(i * adim)] for i in range(min(en_cok, len(bulunan)))]


def sayfa_resmi(yol, sayfa_no, genislik=1200):
    with KILIT, pdf_ac(yol) as belge:
        sayfa = belge[sayfa_no - 1]
        oran = genislik / sayfa.rect.width
        return sayfa.get_pixmap(matrix=pymupdf.Matrix(oran, oran), alpha=False).tobytes("png")


def temizle(metin):
    metin = unicodedata.normalize("NFC", metin).replace("\u00ad", "").replace("\ufffd", "")
    return CIFT_ISARET.sub(r"\1", metin).strip()


def cumlelere_bol(kelimeler):
    """Kelimeleri cümlelere ayırır. Yeni bir başlık, madde veya paragraf da yeni cümledir."""
    sag_sinir = max((k.kutu[2] for k in kelimeler), default=1)
    cumleler, cumle = [], []
    for kelime in kelimeler:
        if cumle and yeni_paragraf(cumle[-1], kelime, sag_sinir):
            cumleler.append(cumle)
            cumle = []
        cumle.append(kelime)
        bitti = CUMLE_SONU.search(kelime.metin) and not CUMLE_SONU_DEGIL.match(kelime.metin)
        if bitti or len(cumle) >= EN_UZUN_CUMLE:
            cumleler.append(cumle)
            cumle = []
    if cumle:
        cumleler.append(cumle)
    return cumleler


def yeni_paragraf(onceki, kelime, sag_sinir):
    """Satır değişince cümle alt satırda sürüyor mu, yoksa başka bir şey mi başlıyor?

    PDF'in kendi paragraf bilgisine güvenilmez (bazı programlar her satırı ayrı paragraf
    yazar), o yüzden yazı boyuna, satır aralığına ve satırın dolup dolmadığına bakılır.
    """
    if (onceki.blok, onceki.satir) == (kelime.blok, kelime.satir):
        return False
    boy = max(kelime.kutu[3] - kelime.kutu[1], 0.001)
    onceki_boy = max(onceki.kutu[3] - onceki.kutu[1], 0.001)
    bosluk = kelime.kutu[1] - onceki.kutu[3]
    if not 0.8 < boy / onceki_boy < 1.25 or bosluk > boy:
        return True
    ayni_satir = -1.5 * boy < bosluk < -0.5 * boy
    satir_dolu = onceki.kutu[2] + (kelime.kutu[2] - kelime.kutu[0]) > sag_sinir - 0.02
    return not (ayni_satir or satir_dolu or kelime.metin[0].islower())


def parcala(cumleler):
    """Art arda gelen cümleleri PARCA_BOYU'nu geçmeyecek şekilde bir araya getirir.

    Sonuç: [{"metin": ..., "cumleler": [{"metin": ..., "kutular": [...]}, ...]}, ...]
    """
    cumleler = [{"metin": birlestir(c), "kutular": satir_kutulari(c)} for c in cumleler]
    gruplar, grup, boy = [], [], 0
    for cumle in cumleler:
        if grup and boy + len(cumle["metin"]) > PARCA_BOYU:
            gruplar.append(grup)
            son = grup[-1]
            grup = [son] if len(grup) > 1 and len(son["metin"]) <= BINDIRME else []
            boy = sum(len(c["metin"]) for c in grup)
        grup.append(cumle)
        boy += len(cumle["metin"])
    if grup:
        gruplar.append(grup)
    return [{"metin": "\n".join(c["metin"] for c in grup), "cumleler": grup} for grup in gruplar]


def birlestir(kelimeler):
    """Kelimeleri metne çevirir; satır sonunda tireyle bölünmüş kelimeleri birleştirir."""
    metin = ""
    for onceki, kelime in zip([None, *kelimeler], kelimeler):
        if onceki is None:
            metin = kelime.metin
        elif (
            len(onceki.metin) > 2
            and onceki.metin.endswith("-")
            and onceki.metin[-2].isalpha()
            and kelime.satir != onceki.satir
            and kelime.metin[0].islower()
        ):
            metin = metin[:-1] + kelime.metin
        else:
            metin += " " + kelime.metin
    return metin


def satir_kutulari(kelimeler):
    """Bir cümlenin sayfada kapladığı yer: her satır için bir dikdörtgen (sayfaya oranla)."""
    satirlar = {}
    for kelime in kelimeler:
        kutu = satirlar.get((kelime.blok, kelime.satir), kelime.kutu)
        satirlar[kelime.blok, kelime.satir] = (
            min(kutu[0], kelime.kutu[0]),
            min(kutu[1], kelime.kutu[1]),
            max(kutu[2], kelime.kutu[2]),
            max(kutu[3], kelime.kutu[3]),
        )
    return [[round(x, 4) for x in kutu] for kutu in satirlar.values()]
