import base64
import json
import os
import re
import secrets
import sqlite3
from pathlib import Path

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.pbkdf2 import PBKDF2HMAC

# Diger uygulamalarin dosyayi acmaya calisip "bozuk" hatasi vermesi icin 16 baytlik sahte basliklar
GIZLEME_MODLARI = {
    "sqlite": {
        "dosya": Path("kasa.db"),
        "baslik": b"SQLite format 3\x00",
        "ad": "Bozuk SQLite (.db)",
    },
    "png": {
        "dosya": Path("sistem_cache.png"),
        "baslik": b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR",
        "ad": "Bozuk PNG (.png)",
    },
    "zip": {
        "dosya": Path("yedek_arsiv.zip"),
        "baslik": b"PK\x03\x04\x14\x00\x00\x00\x08\x00\x00\x00\x00\x00\x00\x00",
        "ad": "Bozuk ZIP (.zip)",
    },
    "kapali": {
        "dosya": Path("kasa.vault"),
        "baslik": b"SIFRE_KASASI_V1\x00",
        "ad": "Kapali (Standart .vault)",
    },
}

# PBKDF2 tekrar sayisi: parola kirma denemelerini yavaslatmak icin yuksek tutuyoruz
KDF_TUR = 480_000

# Her kilit blogu sabit 76 bayt: 16 bayt salt + 12 bayt nonce + 32 bayt anahtar + 16 bayt dogrulama etiketi
KILIT_BOYUTU = 76
KURTARMA_ETIKETI = b"kurtarma-kilidi"


def varsayilan_ayarlar(gizleme_modu="sqlite"):
    return {
        "gizleme_modu": gizleme_modu,
        "usb_kilidi": False,
        "usb_seri_kilidi": False,
        "usb_canli_kilit": False,
        "anlik_kayit": False,
        "sifre_maskele": True,
        "gecikme_acik": True,
        "imha_acik": False,
        "imha_limiti": 5,
        "kurtarma_var": False,
        "pano_temizle": True,
        "pano_suresi": 20,
    }


def anahtar_turet(girdi_bayt, salt):
    # Parola veya kurtarma kodundan 32 baytlik (256-bit) AES anahtari uretir
    kdf = PBKDF2HMAC(
        algorithm=hashes.SHA256(),
        length=32,
        salt=salt,
        iterations=KDF_TUR,
    )
    return kdf.derive(girdi_bayt)


def giris_anahtari_hesapla(parola, ayarlar, salt, usb_seri=None, usb_anahtar=None):
    # USB kilidi aciksa parola + USB'deki 32 baytlik anahtar (+ istenirse seri no) birlestirilir.
    # Boylece USB olmadan dogru parola girilse bile matematiksel olarak ayni AES anahtari cikmaz.
    parcalar = [parola.encode("utf-8")]

    if ayarlar["usb_kilidi"]:
        if not usb_anahtar:
            raise ValueError("USB anahtari eksik.")
        parcalar.append(b"|usb:" + usb_anahtar)

        if ayarlar["usb_seri_kilidi"]:
            if not usb_seri:
                raise ValueError("USB seri numarasi eksik.")
            parcalar.append(b"|seri:" + usb_seri.encode("ascii"))

    return anahtar_turet(b"".join(parcalar), salt)


# --- KURTARMA KODU ---

def kurtarma_kodu_uret():
    # 16 rastgele bayti okunabilir XXXX-XXXX-... bicimine cevirir
    ham = base64.b32encode(secrets.token_bytes(16)).decode("ascii").rstrip("=")
    return "-".join(ham[i : i + 4] for i in range(0, len(ham), 4))


def kurtarma_kilidi_yap(kasa_anahtari, kurtarma_kodu):
    # Asil kasa anahtarini kurtarma koduyla ayri bir kutuda sarip sakliyoruz
    temiz = re.sub(r"[\s\-]", "", kurtarma_kodu).upper().encode("ascii")
    salt = os.urandom(16)
    nonce = os.urandom(12)
    anahtar = anahtar_turet(b"kurtarma:" + temiz, salt)
    sarili = AESGCM(anahtar).encrypt(nonce, kasa_anahtari, KURTARMA_ETIKETI)
    return salt + nonce + sarili


def kurtarma_kilidi_ac(kilit_bayt, kurtarma_kodu):
    temiz = re.sub(r"[\s\-]", "", kurtarma_kodu).upper().encode("ascii")
    salt = kilit_bayt[:16]
    nonce = kilit_bayt[16:28]
    sarili = kilit_bayt[28:76]
    anahtar = anahtar_turet(b"kurtarma:" + temiz, salt)
    return AESGCM(anahtar).decrypt(nonce, sarili, KURTARMA_ETIKETI)


# --- RAM ICI SQLITE ---

def bos_veritabani_ac():
    # ':memory:' veritabaninin sadece RAM'de yasamasini saglar, diske hic duz dosya yazilmaz
    db = sqlite3.connect(":memory:", check_same_thread=False)
    db.row_factory = sqlite3.Row
    db.execute(
        """
        CREATE TABLE IF NOT EXISTS kayitlar (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            platform TEXT NOT NULL,
            kullanici_adi TEXT NOT NULL,
            sifre TEXT NOT NULL,
            notlar TEXT DEFAULT '',
            totp_kod TEXT DEFAULT '',
            tarih TEXT NOT NULL
        )
        """
    )
    db.commit()
    return db


# --- KASA DOSYASI OKUMA / YAZMA / IMHA ---

def mevcut_kasayi_bul():
    for mod, bilgi in GIZLEME_MODLARI.items():
        if bilgi["dosya"].is_file():
            return mod, bilgi["dosya"]
    return None


def kasa_bilgisini_oku(dosya):
    # Dosyanin basindaki sahte basligi ve JSON ayarlarini okur (veritabani hala sifrelidir)
    ham = dosya.read_bytes()
    if len(ham) < 18 + KILIT_BOYUTU + 28:
        raise ValueError("Kasa dosyasi eksik veya bozuk.")

    baslik = ham[:16]
    mod_adi = None
    for mod, bilgi in GIZLEME_MODLARI.items():
        if baslik == bilgi["baslik"]:
            mod_adi = mod
            break

    if not mod_adi:
        raise ValueError("Bu dosya bizim kasa formatimizda degil.")

    ayar_uzunluk = int.from_bytes(ham[16:18], "big")
    veri_baslangic = 18 + ayar_uzunluk
    if len(ham) < veri_baslangic + KILIT_BOYUTU + 28:
        raise ValueError("Kasa basligi bozulmus.")

    try:
        ayarlar = json.loads(ham[18:veri_baslangic].decode("utf-8"))
    except Exception:
        raise ValueError("Kasa ayarlari okunamadi.")

    ayarlar["gizleme_modu"] = mod_adi
    return ayarlar, ham, veri_baslangic


def kasayi_kaydet(durum):
    """
    RAM'deki veritabanini alir, kasa_anahtari ile sifreler ve basina sahte baslik ekleyip
    diske yazar. Ayar JSON'i AES-GCM'e dogrulama verisi (AAD) olarak verildigi icin
    biri dosyayi not defterinden acip ayarlari degistirirse kasa bir daha acilmaz.
    """
    with durum["kilit"]:
        ayarlar = durum["ayarlar"]
        mod_bilgi = GIZLEME_MODLARI[ayarlar["gizleme_modu"]]
        hedef = mod_bilgi["dosya"]
        baslik = mod_bilgi["baslik"]

        # Kurtarma blogu varsa ayarda da isaretle
        kurtarma_blogu = durum["kurtarma_blogu"]
        ayarlar["kurtarma_var"] = kurtarma_blogu is not None

        # RAM'deki SQLite veritabanini tek parca bayt dizisine ceviriyoruz
        durum["db"].commit()
        ham_db = durum["db"].serialize()

        # Dosya on eki: 16 bayt sahte baslik + 2 bayt uzunluk + ayarlar JSON
        ayar_bayt = json.dumps(ayarlar, sort_keys=True).encode("utf-8")
        on_ek = baslik + len(ayar_bayt).to_bytes(2, "big") + ayar_bayt

        # 1) Asil kasa anahtarini parola (+ opsiyonel USB) ile sariyoruz
        kasa_anahtari = durum["kasa_anahtari"]
        salt = os.urandom(16)
        nonce = os.urandom(12)
        giris_anahtari = giris_anahtari_hesapla(
            durum["parola"], ayarlar, salt, durum["usb_seri"], durum["usb_anahtar"]
        )
        ana_kilit = salt + nonce + AESGCM(giris_anahtari).encrypt(nonce, kasa_anahtari, on_ek)

        # 2) Veritabanini asil kasa anahtariyla sifreliyoruz
        db_nonce = os.urandom(12)
        sifreli_db = AESGCM(kasa_anahtari).encrypt(db_nonce, ham_db, on_ek)

        # Tum parcalari birlestir
        parcalar = [on_ek, ana_kilit]
        if kurtarma_blogu:
            parcalar.append(kurtarma_blogu)
        parcalar.extend([db_nonce, sifreli_db])
        son_paket = b"".join(parcalar)

        # Once gecici dosyaya yazip sonra degistiriyoruz (yazarken elektrik kesilirse kasa yanmasin)
        gecici = hedef.with_suffix(".tmp")
        gecici.write_bytes(son_paket)
        os.replace(gecici, hedef)

        # Kullanici gizleme modunu degistirdiyse eski uzantili dosyayi sil
        eski_dosya = durum.get("aktif_dosya")
        if eski_dosya and eski_dosya != hedef and eski_dosya.exists():
            eski_dosya.unlink(missing_ok=True)

        durum["aktif_dosya"] = hedef
        return hedef


def veritabanini_coz(ham, veri_baslangic, ayarlar, kasa_anahtari):
    # Kasa anahtari bulunduktan sonra sifreli SQLite baytlarini acip RAM'e yukler
    on_ek = ham[:veri_baslangic]
    konum = veri_baslangic + KILIT_BOYUTU

    kurtarma_blogu = None
    if ayarlar.get("kurtarma_var"):
        kurtarma_blogu = ham[konum : konum + KILIT_BOYUTU]
        konum += KILIT_BOYUTU

    db_nonce = ham[konum : konum + 12]
    sifreli_db = ham[konum + 12 :]

    ham_db = AESGCM(kasa_anahtari).decrypt(db_nonce, sifreli_db, on_ek)

    db = sqlite3.connect(":memory:", check_same_thread=False)
    db.row_factory = sqlite3.Row
    db.deserialize(ham_db)
    db.execute("SELECT COUNT(*) FROM kayitlar").fetchone()
    return db, kurtarma_blogu


def ana_kilidi_ac(ham, veri_baslangic, parola, ayarlar, usb_seri=None, usb_anahtar=None):
    # Parola (+ varsa USB) ile asil kasa anahtarini cozup dondurur
    on_ek = ham[:veri_baslangic]
    kilit_blogu = ham[veri_baslangic : veri_baslangic + KILIT_BOYUTU]

    salt = kilit_blogu[:16]
    nonce = kilit_blogu[16:28]
    sarili = kilit_blogu[28:76]

    giris_anahtari = giris_anahtari_hesapla(parola, ayarlar, salt, usb_seri, usb_anahtar)
    return AESGCM(giris_anahtari).decrypt(nonce, sarili, on_ek)


def kasayi_imha_et(dosya):
    # Kendi kendini imha: dosyayi direkt silmek yerine ustune rastgele veri ve sifir yazip siliyoruz
    if not dosya.is_file():
        return
    boyut = max(dosya.stat().st_size, 4096)
    with dosya.open("r+b") as f:
        for dolgu in (os.urandom(boyut), b"\x00" * boyut):
            f.seek(0)
            f.write(dolgu)
            f.flush()
            os.fsync(f.fileno())
    dosya.unlink(missing_ok=True)