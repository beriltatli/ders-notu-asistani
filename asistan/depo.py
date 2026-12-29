"""Belgelerin ve parçaların tutulduğu SQLite veritabanı.

Her ziyaretçinin tarayıcısında rastgele bir oturum numarası durur ve bütün sorgular ona
göre süzülür. Böylece aynı adrese giren iki kişi birbirinin PDF'ini göremez.
"""

import json
import sqlite3
import time
import uuid
from contextlib import contextmanager

import numpy as np

from .ayarlar import VERI

TABLOLAR = """
CREATE TABLE IF NOT EXISTS belge (
    id TEXT PRIMARY KEY,
    oturum TEXT NOT NULL,
    ad TEXT NOT NULL,
    sayfa INTEGER NOT NULL,
    durum TEXT NOT NULL DEFAULT 'isleniyor',   -- isleniyor, hazir, hata
    islenen INTEGER NOT NULL DEFAULT 0,        -- kaç sayfa okundu
    metinsiz INTEGER NOT NULL DEFAULT 0,       -- içinde metin olmayan (taranmış) sayfa sayısı
    hata TEXT,
    eklendi REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS parca (
    id INTEGER PRIMARY KEY,
    belge_id TEXT NOT NULL REFERENCES belge(id) ON DELETE CASCADE,
    sayfa INTEGER NOT NULL,
    metin TEXT NOT NULL,
    cumleler TEXT NOT NULL,   -- JSON: her cümlenin metni ve sayfadaki yeri
    vektor BLOB NOT NULL      -- parçanın anlamını temsil eden sayılar (float32)
);
CREATE INDEX IF NOT EXISTS belge_oturum ON belge(oturum);
CREATE INDEX IF NOT EXISTS parca_belge ON parca(belge_id);
"""


@contextmanager
def baglanti():
    bag = sqlite3.connect(VERI / "notlar.db", timeout=30)
    bag.row_factory = sqlite3.Row
    bag.execute("PRAGMA foreign_keys = ON")
    try:
        with bag:
            yield bag
    finally:
        bag.close()


def kur():
    (VERI / "pdf").mkdir(parents=True, exist_ok=True)
    with baglanti() as bag:
        bag.executescript(TABLOLAR)


def pdf_yolu(belge_id):
    return VERI / "pdf" / f"{belge_id}.pdf"


def belge_ekle(oturum, ad, sayfa):
    belge_id = uuid.uuid4().hex
    with baglanti() as bag:
        bag.execute(
            "INSERT INTO belge (id, oturum, ad, sayfa, eklendi) VALUES (?, ?, ?, ?, ?)",
            (belge_id, oturum, ad, sayfa, time.time()),
        )
    return belge_id


def belgeler(oturum):
    with baglanti() as bag:
        satirlar = bag.execute(
            "SELECT id, ad, sayfa, durum, islenen, metinsiz, hata FROM belge WHERE oturum = ? ORDER BY eklendi",
            (oturum,),
        )
        return [dict(satir) for satir in satirlar]


def belge(oturum, belge_id):
    return next((b for b in belgeler(oturum) if b["id"] == belge_id), None)


def belge_sil(oturum, belge_id):
    with baglanti() as bag:
        silinen = bag.execute("DELETE FROM belge WHERE id = ? AND oturum = ?", (belge_id, oturum)).rowcount
    if silinen:
        pdf_yolu(belge_id).unlink(missing_ok=True)
    return bool(silinen)


def yarim_kalanlar():
    with baglanti() as bag:
        return [dict(s) for s in bag.execute("SELECT id, ad, sayfa FROM belge WHERE durum = 'isleniyor'")]


def belge_guncelle(belge_id, **alanlar):
    """Belge bu arada silindiyse False döner, işleyici de durur."""
    atamalar = ", ".join(f"{alan} = ?" for alan in alanlar)
    with baglanti() as bag:
        return bag.execute(f"UPDATE belge SET {atamalar} WHERE id = ?", (*alanlar.values(), belge_id)).rowcount > 0


def parcalari_sil(belge_id):
    with baglanti() as bag:
        bag.execute("DELETE FROM parca WHERE belge_id = ?", (belge_id,))


def parca_ekle(belge_id, parcalar, vektorler):
    """parcalar: [(sayfa, {"metin", "cumleler"})], vektorler: aynı sırada numpy dizisi"""
    with baglanti() as bag:
        bag.executemany(
            "INSERT INTO parca (belge_id, sayfa, metin, cumleler, vektor) VALUES (?, ?, ?, ?, ?)",
            [
                (belge_id, sayfa, p["metin"], json.dumps(p["cumleler"], ensure_ascii=False), v.tobytes())
                for (sayfa, p), v in zip(parcalar, vektorler, strict=True)
            ],
        )


def parcalar(oturum, belge_idler):
    """Seçilen belgelerin bütün parçaları ve vektörleri (satır satır aynı sırada)."""
    soru_isaretleri = ",".join("?" * len(belge_idler))
    with baglanti() as bag:
        satirlar = bag.execute(
            f"""SELECT parca.id, belge_id, ad, parca.sayfa, metin, cumleler, vektor
                FROM parca JOIN belge ON belge.id = belge_id
                WHERE oturum = ? AND durum = 'hazir' AND belge_id IN ({soru_isaretleri})
                ORDER BY eklendi, parca.id""",
            (oturum, *belge_idler),
        ).fetchall()
    if not satirlar:
        return [], None
    vektorler = np.frombuffer(b"".join(s["vektor"] for s in satirlar), dtype=np.float32)
    return [dict(s) for s in satirlar], vektorler.reshape(len(satirlar), -1)
