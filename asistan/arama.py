"""Anlama göre arama: soru da not parçaları da sayı dizisine (vektöre) çevrilir,
soruya en yakın parçalar bulunur.

Model çok dilli olduğu için Türkçe soru, İngilizce veya Hintçe nottaki doğru sayfayı da
bulur. Kelime eşleştirmesi (BM25) eklemek denendi: aynı dilde fark etmedi, farklı dilde
sonucu ciddi biçimde bozdu, o yüzden yok.
"""

import json
import re

import numpy as np
import ollama

from . import depo
from .ayarlar import ARAMA_MODELI, KAYNAK_SAYISI

# Belirli bir bilgiyi değil notun bütününü soran cümleler. Bunlara benzeyen sorularda
# en yakın parça aranmaz, notun geneline bakılır (bkz. genel_bakis).
GENEL_SORULAR = [
    "Bu not ne anlatıyor?",
    "Bu PDF'i özetle",
    "Hangi konular işleniyor?",
    "What is this document about?",
    "Summarize these notes",
    "What are the main topics?",
    "यह नोट्स किस बारे में हैं?",
    "इस PDF का सारांश दें",
    "मुख्य विषय क्या हैं?",
]
GENEL_ESIK = 0.66
GENEL_SAYFA = 16  # genel sorularda en çok kaç sayfanın başına bakılır
GENEL_BOY = 250  # o sayfaların başından yaklaşık kaç karakter alınır

KELIME = re.compile(r"[\w\u0900-\u0963]+")  # \w, Hintçe ünlü işaretlerini kapsamaz
TURKCE = re.compile(r"[çğışöüÇĞİŞÖÜ]")


def vektorler(metinler):
    yanit = ollama.embed(model=ARAMA_MODELI, input=metinler, keep_alive="5m")
    dizi = np.array(yanit.embeddings, dtype=np.float32)
    return dizi / np.linalg.norm(dizi, axis=1, keepdims=True)


# "title: ... | text: ..." ve "task: ... | query: ..." embeddinggemma'nın beklediği kalıplar.
def parca_vektorleri(belge_adi, metinler):
    return vektorler([f"title: {belge_adi} | text: {metin}" for metin in metinler])


def soru_vektorleri(sorular):
    return vektorler([f"task: search result | query: {soru}" for soru in sorular])


def cumle_vektorleri(cumleler):
    return vektorler([f"task: sentence similarity | query: {cumle}" for cumle in cumleler])


def bul(oturum, belge_idler, soru, onceki_soru=None):
    """(parçalar, genel) döndürür. Parçalar sorunun cevabının bulunabileceği yerler, en
    ilgilisi başta; genel ise sorunun notun bütünü hakkında olup olmadığı.
    """
    parcalar, matris = depo.parcalar(oturum, belge_idler)
    if not parcalar:
        return [], False
    if genel_mi(soru):
        return genel_bakis(parcalar), True

    # "Verimini nasıl artırırım?" gibi devam soruları tek başına anlamsız, önceki soruyla
    # birlikte de aranır. Konu değişmiş olabilir diye iki listeden sırayla birer tane alınır.
    aramalar = [soru, f"{onceki_soru} {soru}"] if onceki_soru else [soru]
    siralar = [np.argsort(-(matris @ vektor)) for vektor in soru_vektorleri(aramalar)]
    secilen = list(dict.fromkeys(i for adaylar in zip(*siralar) for i in adaylar))
    return [parcalar[i] for i in secilen[:KAYNAK_SAYISI]], False


def genel_mi(soru):
    soru_v, *ornekler = cumle_vektorleri([soru, *GENEL_SORULAR])
    return float(np.max(np.array(ornekler) @ soru_v)) >= GENEL_ESIK


def genel_bakis(parcalar):
    """Nota eşit aralıklarla yayılmış sayfaların başları; konu başlıkları çoğunlukla orada."""
    ilkler = {}
    for parca in parcalar:
        ilkler.setdefault((parca["belge_id"], parca["sayfa"]), parca)
    sayfalar = list(ilkler.values())
    adim = max(1, len(sayfalar) / GENEL_SAYFA)
    secilen = [sayfalar[int(i * adim)] for i in range(min(GENEL_SAYFA, len(sayfalar)))]
    return [bas_tarafi(parca) for parca in secilen]


def bas_tarafi(parca):
    cumleler, boy = [], 0
    for cumle in json.loads(parca["cumleler"]):
        boy += len(cumle["metin"])
        if cumleler and boy > GENEL_BOY:
            break
        cumleler.append(cumle)
    return {**parca, "metin": "\n".join(c["metin"] for c in cumleler), "cumleler": json.dumps(cumleler)}


def benzerlikler(cumleler, adaylar):
    """Her cümlenin her adaya ne kadar benzediği (satırlar cümleler, sütunlar adaylar)."""
    vektor = cumle_vektorleri([*cumleler, *adaylar])
    return vektor[: len(cumleler)] @ vektor[len(cumleler) :].T


def kelime_benzerlikleri(cumleler, adaylar):
    """Ortak kelimelerin oranı (0-1). Farklı dillerde sıfıra yakındır, zararı olmaz."""
    a, b = [kokler(c) for c in cumleler], [kokler(c) for c in adaylar]
    return np.array([[2 * len(x & y) / max(1, len(x) + len(y)) for y in b] for x in a])


def kokler(metin):
    """Kelimelerin ilk beş harfi: "sistemin" ve "sistemde" aynı sayılsın diye."""
    metin = metin.replace("İ", "i").replace("I", "ı" if TURKCE.search(metin) else "i").lower()
    return {kelime[:5] for kelime in KELIME.findall(metin)}
