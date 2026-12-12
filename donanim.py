import ctypes
from ctypes import wintypes
import os
import string
import sys
import threading
import time
from pathlib import Path

# USB bellegin kok klasorune koyacagimiz gizli 32 baytlik anahtar dosyasi
USB_DOSYA_ADI = ".cyberkey.bin"

# Windows API sabitleri
CIKARILABILIR_DISK = 2
GIZLI_DOSYA = 0x02
NORMAL_DOSYA = 0x80
PANO_METIN = 13
BELLEK_TASINABILIR = 0x0002

# 64-bit Windows'ta bellek adresleri kesilip programi cokertmesin diyectypes tiplerini tanimliyoruz
if os.name == "nt":
    _user32 = ctypes.windll.user32
    _kernel32 = ctypes.windll.kernel32

    _kernel32.GlobalAlloc.argtypes = [wintypes.UINT, ctypes.c_size_t]
    _kernel32.GlobalAlloc.restype = wintypes.HGLOBAL
    _kernel32.GlobalLock.argtypes = [wintypes.HGLOBAL]
    _kernel32.GlobalLock.restype = ctypes.c_void_p
    _kernel32.GlobalUnlock.argtypes = [wintypes.HGLOBAL]
    _kernel32.GlobalFree.argtypes = [wintypes.HGLOBAL]

    _user32.OpenClipboard.argtypes = [wintypes.HWND]
    _user32.SetClipboardData.argtypes = [wintypes.UINT, wintypes.HANDLE]
    _user32.SetClipboardData.restype = wintypes.HANDLE
    _user32.GetClipboardData.argtypes = [wintypes.UINT]
    _user32.GetClipboardData.restype = wintypes.HANDLE


# --- USB BELLEK ISLEMLERI ---

def usbleri_listele():
    # A'dan Z'ye tum surucu harflerini gezip sadece cikarilabilir USB olanlari aliyoruz
    if os.name != "nt":
        return []

    bulunanlar = []
    for harf in string.ascii_uppercase:
        yol = f"{harf}:\\"
        if _kernel32.GetDriveTypeW(yol) != CIKARILABILIR_DISK:
            continue

        isim_alani = ctypes.create_unicode_buffer(261)
        seri_no = ctypes.c_ulong(0)

        # Surucu ismini ve Windows birim seri numarasini okuyoruz
        basarili = _kernel32.GetVolumeInformationW(
            yol, isim_alani, len(isim_alani), ctypes.byref(seri_no), None, None, None, 0
        )
        if not basarili:
            continue

        # Seri numarasini okunabilir hex bicimine (orn: 4A2F-91C0) ceviriyoruz
        ust = (seri_no.value >> 16) & 0xFFFF
        alt = seri_no.value & 0xFFFF
        seri_yazi = f"{ust:04X}-{alt:04X}"

        bulunanlar.append({
            "harf": harf,
            "yol": Path(yol),
            "isim": isim_alani.value or "Isimsiz USB",
            "seri": seri_yazi,
        })

    return bulunanlar


def usb_sec_ve_anahtar_yaz():
    # Kullaniciya USB sectirir ve icine rastgele 32 baytlik gizli anahtar kaydeder
    while True:
        liste = usbleri_listele()
        if not liste:
            cevap = input("Takili USB bulunamadi. Takip Enter'a bas (iptal icin q): ").strip().lower()
            if cevap == "q":
                return None
            continue

        print("\nTakili USB bellekler:")
        for i, usb in enumerate(liste, 1):
            print(f"  {i}) {usb['harf']}:\\ ({usb['isim']}) - Seri: {usb['seri']}")
        print("  0) Iptal")

        secim = input("Secimin: ").strip()
        if secim == "0":
            return None

        try:
            secilen = liste[int(secim) - 1]
        except (ValueError, IndexError):
            print("Gecersiz secim.")
            continue

        hedef = secilen["yol"] / USB_DOSYA_ADI

        # Dosya daha once gizli olarak varsa, Windows uzerine yazmaya izin versin diye once normale cekiyoruz
        if hedef.exists():
            _kernel32.SetFileAttributesW(str(hedef), NORMAL_DOSYA)

        yeni_anahtar = os.urandom(32)
        hedef.write_bytes(yeni_anahtar)

        # Yanlislikla silinmesin diye gizli dosya olarak isaretliyoruz
        _kernel32.SetFileAttributesW(str(hedef), GIZLI_DOSYA)

        return secilen["seri"], yeni_anahtar, f"{secilen['harf']}:\\"


def anahtarli_usbleri_bul():
    # Takili USB'lerden hangisinde .cyberkey.bin dosyasi varsa onu dondurur
    sonuc = []
    for usb in usbleri_listele():
        dosya = usb["yol"] / USB_DOSYA_ADI
        if dosya.is_file():
            try:
                veri = dosya.read_bytes()
                if len(veri) == 32:
                    usb["anahtar"] = veri
                    sonuc.append(usb)
            except OSError:
                continue
    return sonuc


def usb_hala_takili_mi(durum):
    # Canli kilit icin: acilista dogrulanan USB'nin hala bilgisayarda olup olmadigina bakar
    aranan_anahtar = durum["usb_anahtar"]
    aranan_seri = durum["usb_seri"]
    seri_zorunlu = durum["ayarlar"]["usb_seri_kilidi"]

    for usb in anahtarli_usbleri_bul():
        if usb["anahtar"] == aranan_anahtar:
            if not seri_zorunlu or usb["seri"] == aranan_seri:
                return True
    return False


def canli_usb_izleyici_baslat(durum, kaydet_fonksiyonu):
    # Arka planda saniyede bir USB'yi kontrol eden ayri bir is parcacigi (thread) baslatir
    def kontrol_dongusu():
        while not durum["durdur"].is_set():
            time.sleep(1)

            with durum["kilit"]:
                if durum["kapandi"]:
                    return

                ayarlar = durum["ayarlar"]
                if not (ayarlar["usb_kilidi"] and ayarlar["usb_canli_kilit"]):
                    continue
                if durum["usb_anahtar"] is None:
                    continue

                if not usb_hala_takili_mi(durum):
                    # USB cekildigi an panoyu sil, veritabanini sifrele ve programi kapat
                    durum["kapandi"] = True
                    pano_temizle()
                    try:
                        dosya = kaydet_fonksiyonu(durum)
                        durum["db"].close()
                        print(f"\n\nUSB cikarildi! Kasa sifrelenip kapatildi ({dosya.name}).")
                    except Exception as hata:
                        print(f"\n\nUSB cikarildi ama kayit sirasinda hata oldu: {hata}")

                    sys.stdout.flush()
                    # Ana program input() icinde bekledigi icin normal exit() yerine os._exit kullaniyoruz
                    os._exit(0)

    is_parcacigi = threading.Thread(target=kontrol_dongusu, daemon=True)
    is_parcacigi.start()


# --- OTOMATIK TEMIZLENEN PANO ---

_pano_kilit = threading.Lock()
_pano_sayac = None
_son_kopyalanan = None


def _panoya_yaz(metin):
    # Windows panosuna UTF-16 metin yazar
    if os.name != "nt":
        return False

    veri = (metin + "\x00").encode("utf-16-le")
    if not _user32.OpenClipboard(None):
        return False

    try:
        _user32.EmptyClipboard()
        if not metin:
            return True

        bellek = _kernel32.GlobalAlloc(BELLEK_TASINABILIR, len(veri))
        if not bellek:
            return False

        adres = _kernel32.GlobalLock(bellek)
        if not adres:
            _kernel32.GlobalFree(bellek)
            return False

        ctypes.memmove(adres, veri, len(veri))
        _kernel32.GlobalUnlock(bellek)

        if not _user32.SetClipboardData(PANO_METIN, bellek):
            _kernel32.GlobalFree(bellek)
            return False
        return True
    finally:
        _user32.CloseClipboard()


def _panodan_oku():
    # Panoda su an hangi metnin durdugunu okur (baska bir sey kopyalandiysa yanlislikla silmeyelim diye)
    if os.name != "nt":
        return None
    if not _user32.OpenClipboard(None):
        return None

    try:
        veri = _user32.GetClipboardData(PANO_METIN)
        if not veri:
            return None
        adres = _kernel32.GlobalLock(veri)
        if not adres:
            return None
        try:
            return ctypes.wstring_at(adres)
        finally:
            _kernel32.GlobalUnlock(veri)
    finally:
        _user32.CloseClipboard()


def panoya_kopyala(metin, oto_temizle, sure_sn):
    global _pano_sayac, _son_kopyalanan

    with _pano_kilit:
        # Onceki kopyalamadan kalan bir zamanlayici varsa iptal et
        if _pano_sayac:
            _pano_sayac.cancel()
            _pano_sayac = None

        if not _panoya_yaz(metin):
            return False

        _son_kopyalanan = metin

        # Sure dolunca sadece panoda hala bizim sifre varsa temizler
        if oto_temizle and sure_sn > 0:
            def sure_bitti():
                with _pano_kilit:
                    if _panodan_oku() == metin:
                        _panoya_yaz("")

            _pano_sayac = threading.Timer(sure_sn, sure_bitti)
            _pano_sayac.daemon = True
            _pano_sayac.start()

        return True


def pano_temizle():
    global _pano_sayac, _son_kopyalanan

    with _pano_kilit:
        if _pano_sayac:
            _pano_sayac.cancel()
            _pano_sayac = None
        if _son_kopyalanan and _panodan_oku() == _son_kopyalanan:
            _panoya_yaz("")
        _son_kopyalanan = None