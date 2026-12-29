"""Uygulamayı başlatır. VS Code'da F5, terminalde:

python baslat.py            yalnızca bu bilgisayar
python baslat.py --herkes   aynı Wi-Fi'deki herkes
"""

import argparse
import os
import shutil
import socket
import subprocess
import sys
import time

import ollama
import uvicorn

from asistan.ayarlar import ARAMA_MODELI, CEVAP_MODELI

OLLAMA_YERLERI = [
    "/Applications/Ollama.app/Contents/Resources/ollama",
    os.path.expandvars(r"%LOCALAPPDATA%\Programs\Ollama\ollama.exe"),
]
# Belleği az bilgisayarlar için: aynı anda tek cevap, sıkıştırılmış önbellek, bulut kapalı.
OLLAMA_AYARLARI = {
    "OLLAMA_NUM_PARALLEL": "1",
    "OLLAMA_FLASH_ATTENTION": "1",
    "OLLAMA_KV_CACHE_TYPE": "q8_0",
    "OLLAMA_NO_CLOUD": "1",
}


def main():
    secenek = argparse.ArgumentParser(description="Ders Notu Asistanı")
    secenek.add_argument("--herkes", action="store_true", help="aynı ağdaki diğer cihazlar da girebilsin")
    secenek.add_argument("--port", type=int, default=8000)
    secenekler = secenek.parse_args()

    ollama_sureci = ollama_ac()
    try:
        modelleri_hazirla()
        port = bos_port(secenekler.port)
        print(f"\n  Adres: http://127.0.0.1:{port}")
        if secenekler.herkes:
            print(f"  Aynı Wi-Fi'dekilere gönder: http://{ag_adresi()}:{port}")
        print("  Durdurmak için Ctrl+C\n", flush=True)
        uvicorn.run(
            "asistan.sunucu:app",
            host="0.0.0.0" if secenekler.herkes else "127.0.0.1",
            port=port,
            log_level="warning",
        )
    finally:
        if ollama_sureci:
            ollama_sureci.terminate()


def ollama_calisiyor():
    try:
        ollama.list()
        return True
    except (ConnectionError, ollama.ResponseError):
        return False


def ollama_ac():
    """Ollama kapalıysa açar ve kapatabilmemiz için sürecini döndürür."""
    if ollama_calisiyor():
        return None
    program = shutil.which("ollama") or next((y for y in OLLAMA_YERLERI if os.path.exists(y)), None)
    if not program:
        sys.exit("Ollama kurulu değil. https://ollama.com/download adresinden kurup tekrar başlat.")
    print("Ollama açılıyor...")
    surec = subprocess.Popen(
        [program, "serve"], env=os.environ | OLLAMA_AYARLARI, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL
    )
    for _ in range(60):
        if ollama_calisiyor():
            return surec
        time.sleep(0.5)
    surec.terminate()
    sys.exit("Ollama açılamadı. Terminalde 'ollama serve' yazıp verdiği hataya bak.")


def modelleri_hazirla():
    kurulu = {m.model for m in ollama.list().models}
    for model in (ARAMA_MODELI, CEVAP_MODELI):
        if model in kurulu:
            continue
        if input(f"{model} modeli kurulu değil, indirilsin mi? (e/h) ").strip().lower() != "e":
            sys.exit("Model olmadan uygulama çalışamaz.")
        for adim in ollama.pull(model, stream=True):
            if adim.total:
                print(f"\r  %{100 * (adim.completed or 0) / adim.total:.0f}  ", end="", flush=True)
        print()


def bos_port(port):
    for aday in range(port, port + 20):
        with socket.socket() as s:
            if s.connect_ex(("127.0.0.1", aday)) != 0:
                return aday
    sys.exit(f"{port} ile {port + 19} arasındaki bütün portlar dolu.")


def ag_adresi():
    """Bu bilgisayarın yerel ağdaki adresi. Bağlantı kurmaz, hangi ağ kartı kullanılırdı diye sorar."""
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        try:
            s.connect(("10.255.255.255", 1))
            return s.getsockname()[0]
        except OSError:
            return "127.0.0.1"


if __name__ == "__main__":
    main()
