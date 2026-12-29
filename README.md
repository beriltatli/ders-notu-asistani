# Ders Notu Asistanı

PDF ders notunu yükle, sorunu sor. Cevap, notunda geçtiği sayfayla birlikte gelir; sarı sayfa numarasına basınca o sayfa açılır ve ilgili satırlar işaretlenir. Türkçe, İngilizce ve Hintçe çalışır, not ile soru farklı dillerde olabilir.

Her şey kendi bilgisayarında çalışır, notların internete gitmez.

![Solda soru ve cevap, sağda cevabın dayandığı sayfa ve işaretli satırlar](docs/ekran.jpg)

## Kurulum

Python 3.11 veya üstü ve [Ollama](https://ollama.com/download) gerekir. Modeller (toplam 4 GB) ilk açılışta sorularak indirilir. 8 GB bellekli bir Mac'te (M3) denendi.

```bash
git clone https://github.com/beriltatli/ders-notu-asistani.git
cd ders-notu-asistani
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
```

## Başlatma

VS Code'da klasörü aç, F5'e bas. Terminalden:

```bash
.venv/bin/python baslat.py
```

Aynı Wi-Fi'deki herkes kullansın istersen VS Code'da "Başlat (aynı Wi-Fi'deki herkes)" seçeneğini seç ya da:

```bash
.venv/bin/python baslat.py --herkes
```

Ekrana gelen ikinci adresi arkadaşlarına gönder. Bilgisayarın açık kalmalı. Herkes yalnızca kendi yüklediği PDF'i görür. Bağlantı şifresizdir, güvenmediğin ağlarda bu seçeneği kullanma.

## Nasıl çalışıyor

1. `pdf_oku.py` PDF'i sayfa sayfa okur ve kısa parçalara böler.
2. `arama.py` her parçayı ve soruyu sayı dizisine çevirir, soruya en yakın 4 parçayı bulur.
3. `cevap.py` modele önce "cevap bu parçalarda var mı?" diye sorar. Yoksa cevap yazdırmaz, varsa yazdırır.
4. Sayfa numarasını model yazmaz: cevabın her cümlesi nottaki en yakın cümleyle eşleştirilir. Karşılığı bulunamayan cümlenin altı noktalı çizilir.

Modeli ve sınırları `asistan/ayarlar.py` dosyasından değiştirebilirsin. Yüklenen PDF'ler `veri` klasöründe durur.

## Bilinen sınırlar

- Model küçüktür, yanlış yazabilir. En çok, not ile cevap farklı dildeyken ve Hintçede hata yapar. Sınava çalışırken işaretli satırı da oku.
- Birbirine benzeyen kavramları karıştırabilir (denemede notta olmayan Norton teoremini Thévenin ile karıştırdı).
- Taranmış, yani resimden oluşan sayfaları okuyamaz.
- Gösterilen numara PDF'teki sayfa sırasıdır, kâğıda basılı numara farklı olabilir.
- Sorular sırayla cevaplanır; aynı anda çok kişi sorarsa beklenir.

## Test

```bash
.venv/bin/pip install httpx2
.venv/bin/python -m unittest discover tests
```

PyMuPDF kütüphanesi AGPL lisanslıdır; projeyi kapalı kaynak bir ürüne çevireceksen lisansına bak.
