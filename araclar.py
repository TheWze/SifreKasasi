import base64
import hashlib
import hmac
import re
import secrets
import string
import time
from collections import Counter
from datetime import datetime

# Analiz sirasinda direkt dusuk puan verilecek en bilinen zayif sifreler
BASIT_SIFRELER = {
    "123456", "12345678", "123456789", "password", "qwerty",
    "admin", "sifre", "12345", "111111", "000000", "abc123",
}


def simdi():
    # Kayitlara tarih damgasi basmak icin standart format
    return datetime.now().strftime("%Y-%m-%d %H:%M")


def rastgele_sifre_uret(uzunluk=16):
    # random modulu tahmin edilebilir oldugu icin kriptografik olarak guvenli secrets kullaniyoruz
    karakterler = string.ascii_letters + string.digits + "!@#$%^&*()-_=+"
    return "".join(secrets.choice(karakterler) for _ in range(uzunluk))


def totp_temizle(gizli_kod):
    # Kullanici bosluklu veya tireli yapistirsa bile sadece buyuk harf/rakam birakir
    return re.sub(r"[\s\-]", "", gizli_kod).upper()


def totp_kod_uret(gizli_kod, sure=30):
    """
    Standart 2FA (TOTP) algoritmasi:
    Su anki zamani 30 saniyelik dilimlere boler, gizli anahtarla HMAC-SHA1 alir
    ve icinden 6 haneli sayi cikarir.
    """
    temiz = totp_temizle(gizli_kod)
    if not temiz:
        raise ValueError("Bos 2FA anahtari.")

    # Base32 uzunlugu 8'in kati olmali, eksikse '=' ile tamamliyoruz
    eksik = (-len(temiz)) % 8
    anahtar = base64.b32decode(temiz + ("=" * eksik), casefold=True)

    su_an = int(time.time())
    zaman_dilimi = su_an // sure
    kalan_saniye = sure - (su_an % sure)

    # Zaman dilimini 8 baytlik sayiya cevirip HMAC-SHA1 ile imzaliyoruz
    zaman_bayt = zaman_dilimi.to_bytes(8, "big")
    ozet = hmac.new(anahtar, zaman_bayt, hashlib.sha1).digest()

    # Standart RFC 6238 kurali: son baytin son 4 biti bize baslangic noktasini verir
    baslangic = ozet[-1] & 0x0F
    parca = int.from_bytes(ozet[baslangic : baslangic + 4], "big") & 0x7FFFFFFF
    kod = parca % 1_000_000

    return f"{kod:06d}", kalan_saniye


def sifre_puanla(sifre):
    # Bir sifreyi uzunluk ve karakter cesitliligine gore 100 uzerinden puanlar
    puan = 100
    sorunlar = []
    kucuk = sifre.lower()

    if len(sifre) < 8:
        puan -= 45
        sorunlar.append("cok kisa (8'den az)")
    elif len(sifre) < 12:
        puan -= 15
        sorunlar.append("kisa (12'den az)")

    if not any(c.islower() for c in sifre):
        puan -= 15
        sorunlar.append("kucuk harf yok")
    if not any(c.isupper() for c in sifre):
        puan -= 15
        sorunlar.append("buyuk harf yok")
    if not any(c.isdigit() for c in sifre):
        puan -= 15
        sorunlar.append("rakam yok")
    if not any(not c.isalnum() for c in sifre):
        puan -= 15
        sorunlar.append("sembol yok")

    if kucuk in BASIT_SIFRELER or any(x in kucuk for x in ("1234", "qwerty", "password")):
        puan -= 35
        sorunlar.append("kolay tahmin edilir")

    return max(0, puan), sorunlar


def saglik_raporu_yazdir(veritabani):
    kayitlar = veritabani.execute(
        "SELECT * FROM kayitlar ORDER BY platform COLLATE NOCASE ASC"
    ).fetchall()

    if not kayitlar:
        print("\nAnaliz edilecek kayit yok.")
        return

    # Ayni sifrenin kac farkli yerde kullanildigini sayiyoruz
    sifre_sayisi = Counter(k["sifre"] for k in kayitlar)

    zayiflar = []
    tekrarlar = []
    eskiler = []
    totp_adet = 0
    toplam_puan = 0
    bugun = datetime.now()

    for k in kayitlar:
        puan, sorunlar = sifre_puanla(k["sifre"])

        if sifre_sayisi[k["sifre"]] > 1:
            puan = max(0, puan - 25)
            tekrarlar.append(f"#{k['id']} {k['platform']} ({k['kullanici_adi']})")

        if sorunlar:
            zayiflar.append((k, puan, sorunlar))

        if (k["totp_kod"] or "").strip():
            totp_adet += 1

        try:
            tarih = datetime.strptime(k["tarih"], "%Y-%m-%d %H:%M")
            gun_farki = (bugun - tarih).days
            if gun_farki >= 90:
                eskiler.append(f"#{k['id']} {k['platform']} ({gun_farki} gunluk)")
        except ValueError:
            pass

        toplam_puan += puan

    ortalama = round(toplam_puan / len(kayitlar))
    durum = "Iyi" if ortalama >= 80 else ("Orta" if ortalama >= 55 else "Zayif")

    print("\n--- Sifre Saglik Raporu ---")
    print(f"Genel Puan        : {ortalama}/100 ({durum})")
    print(f"Toplam Kayit      : {len(kayitlar)}")
    print(f"2FA Ekli Kayit    : {totp_adet}/{len(kayitlar)}")
    print(f"Zayif Sifreler    : {len(zayiflar)}")
    print(f"Tekrar Kullanilan : {len(tekrarlar)}")
    print(f"90+ Gunluk Eski   : {len(eskiler)}")

    if zayiflar:
        print("\nZayif veya eksik sifreler:")
        for k, p, nedenler in zayiflar:
            print(f"  - #{k['id']} {k['platform']} ({p}/100): {', '.join(nedenler)}")

    if tekrarlar:
        print("\nAyni sifreyi kullanan hesaplar:")
        for t in tekrarlar:
            print(f"  - {t}")

    if eskiler:
        print("\nUzun suredir degismeyenler:")
        for e in eskiler:
            print(f"  - {e}")