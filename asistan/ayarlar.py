"""Değiştirmek isteyebileceğin her şey burada."""

from pathlib import Path

# Ollama'da kurulu modeller (terminalde "ollama list" ile görülür)
CEVAP_MODELI = "gemma3:4b"
ARAMA_MODELI = "embeddinggemma:300m"

# Yüklenen PDF'ler ve veritabanı bu klasörde durur. Klasörü silersen her şey sıfırlanır.
VERI = Path(__file__).resolve().parent.parent / "veri"

# Yükleme sınırları (kişi başına)
EN_BUYUK_PDF_MB = 50
EN_COK_SAYFA = 1000
EN_COK_BELGE = 30

# Bir soru için modele verilen parça sayısı. Artırırsan cevap yavaşlar.
KAYNAK_SAYISI = 4
