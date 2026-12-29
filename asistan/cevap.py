"""Bulunan parçaları modele okutur, cevabı yazdırır ve her cümlenin dayandığı yeri bulur.

Küçük modeller bilmediğini söylemek yerine uydurmaya, sayfa numarasını da yanlış yazmaya
yatkındır. Bu yüzden iki iş modele bırakılmaz:
- Önce "cevap hangi notta yazıyor?" diye sorulur; hiçbirinde yoksa cevap yazdırılmaz.
- Sayfa numarasını model yazmaz. Cevaptaki her cümle nottaki en yakın cümleyle eşleştirilir,
  karşılığı bulunamayan cümle ekranda ayrıca belli edilir.
"""

import json
import logging
import math
import re
from contextlib import aclosing

import ollama
from starlette.concurrency import run_in_threadpool

from . import arama
from .ayarlar import CEVAP_MODELI

gunluk = logging.getLogger("uvicorn.error")

YONERGE = {
    "tr": {
        "notlar": "Notlar",
        "onceki_soru": "Önceki soru",
        "onceki_cevap": "Önceki cevap",
        "soru": "Soru",
        "hangisi": "Bu sorunun cevabı hangi notta açıkça yazıyor? Yalnızca notun numarasını yaz. Hiçbirinde yazmıyorsa 0 yaz.",
        "cevapla": "Soruyu yukarıdaki notlara dayanarak cevapla. Notlar başka bir dilde olsa bile cevabı Türkçe yaz. Doğrudan cevapla: en fazla 3 cümle ya da kısa bir liste. Notlardaki ifadelere bağlı kal; notlarda olmayan bir bilgi veya neden ekleme, sorulmayan şeyi yazma. Notlardan söz etme, not numarası yazma.",
        "ozetle": "Yukarıdakiler notların farklı sayfalarının başlarıdır. Soruyu bunlara dayanarak Türkçe cevapla: önce tek cümleyle notların konusunu söyle, sonra işlenen konuları kısa maddeler halinde yaz. Burada geçmeyen bir konu ekleme. Not numarası yazma.",
    },
    "en": {
        "notlar": "Notes",
        "onceki_soru": "Previous question",
        "onceki_cevap": "Previous answer",
        "soru": "Question",
        "hangisi": "Which note explicitly contains the answer to this question? Write only the number of the note. If none of them does, write 0.",
        "cevapla": "Answer the question from the notes above. Write in English even if the notes are in another language. Answer directly, in at most 3 sentences or a short list. Stay close to the wording of the notes; add no fact or reason that is not in them, and nothing that was not asked. Do not mention the notes or their numbers.",
        "ozetle": "The notes above are the beginnings of different pages. Answer the question in English based on them: first say in one sentence what the notes are about, then list the topics as short bullet points. Do not add a topic that does not appear here. Do not write note numbers.",
    },
    "hi": {
        "notlar": "नोट्स",
        "onceki_soru": "पिछला प्रश्न",
        "onceki_cevap": "पिछला उत्तर",
        "soru": "प्रश्न",
        "hangisi": "इस प्रश्न का उत्तर किस नोट में स्पष्ट रूप से लिखा है? केवल नोट की संख्या लिखें। यदि किसी में नहीं है तो 0 लिखें।",
        "cevapla": "ऊपर के नोट्स के आधार पर प्रश्न का उत्तर दें। नोट्स किसी और भाषा में हों, तब भी उत्तर हिंदी में लिखें। सीधा उत्तर दें: अधिकतम 3 वाक्य या एक छोटी सूची। नोट्स के शब्दों के करीब रहें; जो तथ्य या कारण नोट्स में नहीं है उसे न जोड़ें, और जो नहीं पूछा गया वह न लिखें। नोट्स का या उनकी संख्या का उल्लेख न करें।",
        "ozetle": "ऊपर नोट्स के अलग-अलग पृष्ठों की शुरुआत दी गई है। इनके आधार पर प्रश्न का उत्तर हिंदी में दें: पहले एक वाक्य में बताएँ कि नोट्स किस बारे में हैं, फिर विषयों को छोटे बिंदुओं में लिखें। जो विषय यहाँ नहीं है, उसे न जोड़ें। नोट की संख्या न लिखें।",
    },
}
AYAR = {"temperature": 0, "num_ctx": 4096}
BELLEKTE_KAL = "5m"  # son sorudan bu kadar sonra model bellekten çıkar

# Küçük modeller bazen takılıp aynı kelimeleri durmadan yazar: sonda dört kez tekrar eden parça.
TAKILDI = re.compile(r"(.{4,80}?)\1{3,}$", re.S)


async def cevapla(oturum, soru, dil, belge_idler, gecmis):
    """Ekrana gönderilecek olayları sırayla üretir: kaynaklar, metin parçaları, bitti."""
    istemci = ollama.AsyncClient()
    onceki_soru = gecmis[-1].soru if gecmis else None
    try:
        parcalar, genel = await run_in_threadpool(arama.bul, oturum, belge_idler, soru, onceki_soru)
        if not parcalar:
            yield {"tip": "hata", "kod": "belge_yok"}
            return
        yield {"tip": "kaynaklar", "kaynaklar": [kaynak(p) for p in parcalar]}

        ana_not = None if genel else await cevabin_notu(istemci, soru, dil, parcalar, gecmis)
        if ana_not == 0:
            yakin = await run_in_threadpool(en_yakin_yerler, soru, parcalar)
            yield {"tip": "bitti", "bulundu": False, "cevap": [], "kaynaklar": yakin}
            return

        metin = ""
        akis = await istemci.chat(
            model=CEVAP_MODELI,
            messages=mesaj(soru, dil, parcalar, gecmis, "ozetle" if genel else "cevapla"),
            stream=True,
            keep_alive=BELLEKTE_KAL,
            options={**AYAR, "num_predict": 600},
        )
        async with aclosing(akis):
            async for olay in akis:
                metin += olay.message.content or ""
                if TAKILDI.search(metin[-400:]):
                    metin = takilmayi_kes(metin)
                    break
                yield {"tip": "metin", "metin": olay.message.content or ""}

        cevap, kaynaklar = await run_in_threadpool(dayandir, metin.strip(), parcalar, ana_not)
        yield {"tip": "bitti", "bulundu": True, "cevap": cevap, "kaynaklar": kaynaklar}
    except (ConnectionError, ollama.ResponseError) as hata:
        gunluk.error("Model cevap veremedi: %s", hata)
        yield {"tip": "hata", "kod": "model_yok"}


def takilmayi_kes(metin):
    """Tekrar eden kısmı atar, ondan önceki son tam cümleye kadar olanı bırakır."""
    saglam = TAKILDI.sub("", metin)
    son = max(saglam.rfind(isaret) for isaret in ".!?।\n")
    return saglam[: son + 1] or saglam


def mesaj(soru, dil, parcalar, gecmis, is_adi):
    """İki istek de aynı metinle başlar, yalnızca sonları farklıdır; ikincisi bu sayede hızlıdır."""
    y = YONERGE[dil]
    bolumler = [f"{y['notlar']}:"]
    bolumler += [f"[{no}]\n{p['metin']}" for no, p in enumerate(parcalar, 1)]
    for tur in gecmis[-1:]:
        bolumler.append(f"{y['onceki_soru']}: {tur.soru}\n{y['onceki_cevap']}: {tur.cevap[:600]}")
    bolumler += [f"{y['soru']}: {soru}", y[is_adi]]
    return [{"role": "user", "content": "\n\n".join(bolumler)}]


async def cevabin_notu(istemci, soru, dil, parcalar, gecmis):
    """Cevabın yazdığı notun numarası, hiçbirinde yazmıyorsa 0. Model tek bir sayı yazar.

    Yazdığı sayıya değil, sayıların olasılıklarına bakılır; bu daha güvenilir çıktı.
    """
    yanit = await istemci.chat(
        model=CEVAP_MODELI,
        messages=mesaj(soru, dil, parcalar, gecmis, "hangisi"),
        keep_alive=BELLEKTE_KAL,
        options={**AYAR, "num_predict": 1},
        logprobs=True,
        top_logprobs=10,
    )
    olasilik = [0.0] * (len(parcalar) + 1)
    for aday in yanit.logprobs[0].top_logprobs:
        yazi = aday.token.strip()
        if yazi.isdecimal() and int(yazi) < len(olasilik):
            olasilik[int(yazi)] += math.exp(aday.logprob)
    return 0 if sum(olasilik[1:]) < olasilik[0] else olasilik.index(max(olasilik[1:]), 1)


# --- Cevabın dayandığı yerler

EN_AZ_BENZERLIK = 0.65  # bunun altındaki cümlelerin çoğu modelin kendi eklemesi çıktı
BASKA_SAYFA_FARKI = 0.06  # başka bir sayfa ancak bu kadar daha benzerse ana sayfanın yerini alır
KELIME_AGIRLIGI = 0.1  # anlamca çok yakın iki cümleden ortak kelimesi çok olan seçilir


def dayandir(metin, parcalar, ana_not=None):
    """Cevabın her cümlesini notlardaki en yakın cümleyle eşleştirir.

    (satırlar, kaynaklar) döndürür. Satır, cümle listesidir: {"metin", "kaynak", "supheli"};
    kaynak, kaynaklar listesindeki numara, supheli ise cümlenin notlarda karşılığı olmaması.

    ana_not, modelin cevabı bulduğunu söylediği parçanın numarası. "Bu yüzden sıfır olur"
    gibi kısa cümleler tek başına her yere benzeyebilir; arada az fark varsa o sayfa seçilir.
    """
    satirlar = [cumlelere_ayir(satir) for satir in metin.split("\n") if satir.strip()]
    cumleler = [sade(c) for satir in satirlar for c in satir]
    adaylar = [(parca, aday) for parca in parcalar for aday in dayanak_adaylari(parca)]
    aday_metinleri = [" ".join(c["metin"] for c in aday) for _, aday in adaylar]
    benzerlik = arama.benzerlikler(cumleler, aday_metinleri)
    puan = benzerlik + KELIME_AGIRLIGI * arama.kelime_benzerlikleri(cumleler, aday_metinleri)
    if ana_not:
        ana_sayfa = sayfasi(parcalar[ana_not - 1])
        puan += [BASKA_SAYFA_FARKI * (sayfasi(parca) == ana_sayfa) for parca, _ in adaylar]

    sayfalar = {}  # sayfa -> {"no", "parca", "cumleler"}
    eslesen = []
    for cumle, sira, satir in zip(cumleler, puan.argmax(axis=1), benzerlik):
        yeterli = satir[sira] >= EN_AZ_BENZERLIK
        # "- Pompa" gibi kısa maddeler ve "Şunlardır:" gibi girişler az benzese de şüpheli değil.
        kisa = len(cumle.split()) < 4 or cumle.endswith(":")
        if not yeterli and not kisa:
            eslesen.append({"kaynak": None, "supheli": True})
            continue
        parca, aday = adaylar[sira]
        yer = sayfalar.setdefault(sayfasi(parca), {"no": len(sayfalar) + 1, "parca": parca, "cumleler": []})
        yer["cumleler"] += [c for c in aday if c not in yer["cumleler"]]
        eslesen.append({"kaynak": yer["no"], "supheli": False})

    siradaki = iter(eslesen)
    satirlar = [[{"metin": cumle, **next(siradaki)} for cumle in satir] for satir in satirlar]
    return satirlar, [alinti(yer["parca"], yer["cumleler"], yer["no"]) for yer in sayfalar.values()]


def sayfasi(parca):
    return parca["belge_id"], parca["sayfa"]


def dayanak_adaylari(parca):
    """Parçanın cümleleri tek tek ve ikişer ikişer.

    "Buna Gibbs olayı denir." gibi bir cümlenin asıl bilgisi bir öncekinde olabilir.
    """
    cumleler = json.loads(parca["cumleler"])
    return [[c] for c in cumleler] + [[a, b] for a, b in zip(cumleler, cumleler[1:])]


def atifli_metin(satirlar):
    """Aynı sayfaya dayanan ardışık cümlelerin yalnızca sonuncusuna atıf konur."""
    yazilan = []
    for satir in satirlar:
        parcalar = []
        for sira, (cumle, no) in enumerate(satir):
            sonraki = satir[sira + 1][1] if sira + 1 < len(satir) else None
            parcalar.append(f"{cumle} [{no}]" if no and no != sonraki else cumle)
        yazilan.append(" ".join(parcalar))
    return "\n".join(yazilan)


def cumlelere_ayir(satir):
    return [c for c in re.split(r"(?<=[.!?।])\s+(?=[^\s\d(])", satir.strip()) if c]


def sade(cumle):
    """Madde işareti ve kalın yazı gibi biçimleri atar."""
    return re.sub(r"^\s*(?:[-*•]|\d+[.)])\s+|[*`#]", "", cumle)


def en_yakin_yerler(soru, parcalar, kac=2):
    """Cevap bulunamadığında gösterilecek, soruya en yakın sayfalar."""
    yerler = {}
    for parca in parcalar:
        yerler.setdefault(sayfasi(parca), parca)
    yakinlar = []
    for no, parca in enumerate(list(yerler.values())[:kac], 1):
        cumleler = json.loads(parca["cumleler"])
        sira = int(arama.benzerlikler([soru], [c["metin"] for c in cumleler])[0].argmax())
        yakinlar.append(alinti(parca, [cumleler[sira]], no))
    return yakinlar


def kaynak(parca):
    return {"belge": parca["belge_id"], "ad": parca["ad"], "sayfa": parca["sayfa"]}


def alinti(parca, cumleler, no):
    return {
        **kaynak(parca),
        "no": no,
        "alinti": " … ".join(c["metin"] for c in cumleler),
        "kutular": [kutu for c in cumleler for kutu in c["kutular"]],
    }
