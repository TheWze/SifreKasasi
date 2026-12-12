import getpass
import os
import threading
import time
from cryptography.exceptions import InvalidTag

import araclar
import donanim
import kasa


def parola_belirle(mesaj="Ana parola (en az 6 karakter): "):
    while True:
        p1 = getpass.getpass(mesaj)
        if len(p1) < 6:
            print("Parola en az 6 karakter olmali.")
            continue
        p2 = getpass.getpass("Parolayi tekrar gir: ")
        if p1 != p2:
            print("Parolalar uyusmuyor.")
            continue
        return p1


def gizleme_modu_sor(varsayilan="sqlite"):
    print("\nBozuk dosya gizleme modu:")
    print("  1) Bozuk SQLite (.db)")
    print("  2) Bozuk PNG (.png)")
    print("  3) Bozuk ZIP (.zip)")
    print("  4) Kapali (.vault)")
    sec = input(f"Secim (bos = {varsayilan}): ").strip()
    harita = {"1": "sqlite", "2": "png", "3": "zip", "4": "kapali"}
    return harita.get(sec, varsayilan)


def yeni_kasa_kur():
    print("\n--- Ilk Kurulum (Tum guvenlik ozellikleri istege baglidir) ---")
    mod = gizleme_modu_sor("sqlite")
    ayarlar = kasa.varsayilan_ayarlar(mod)

    usb_seri = None
    usb_anahtar = None

    if input("\nUSB Donanim Kilidi acilsin mi? (e/h): ").strip().lower() == "e":
        secim = donanim.usb_sec_ve_anahtar_yaz()
        if secim:
            usb_seri, usb_anahtar, surucu = secim
            ayarlar["usb_kilidi"] = True
            ayarlar["usb_seri_kilidi"] = input("USB kopyalama korumasi (Seri No) acilsin mi? (E/h): ").strip().lower() != "h"
            ayarlar["usb_canli_kilit"] = input("USB cikarilinca aninda kilitlensin mi? (E/h): ").strip().lower() != "h"
            print(f"USB hazirlandi: {surucu} (Seri: {usb_seri})")
        else:
            print("USB kilidi kapali birakildi.")

    kurtarma_ister = input("Tek seferlik kurtarma kodu olusturulsun mu? (E/h): ").strip().lower() != "h"
    ayarlar["imha_acik"] = input("5 hatali giriste kasa kendini imha etsin mi? (e/h): ").strip().lower() == "e"

    parola = parola_belirle("\nAna parola belirle (en az 6 karakter): ")

    # Veritabanini sifreleyecek asil 32 baytlik rastgele anahtar
    kasa_anahtari = os.urandom(32)
    kurtarma_blogu = None

    if kurtarma_ister:
        kod = kasa.kurtarma_kodu_uret()
        kurtarma_blogu = kasa.kurtarma_kilidi_yap(kasa_anahtari, kod)
        ayarlar["kurtarma_var"] = True
        print("\nTek seferlik kurtarma kodun (bunu bir yere not et, tekrar gosterilmez):")
        print(f"  {kod}")
        input("Not aldiysan Enter'a bas...")

    durum = {
        "kilit": threading.RLock(),
        "durdur": threading.Event(),
        "kapandi": False,
        "parola": parola,
        "kasa_anahtari": kasa_anahtari,
        "kurtarma_blogu": kurtarma_blogu,
        "usb_seri": usb_seri,
        "usb_anahtar": usb_anahtar,
        "ayarlar": ayarlar,
        "aktif_dosya": kasa.GIZLEME_MODLARI[mod]["dosya"],
        "db": kasa.bos_veritabani_ac(),
    }
    dosya = kasa.kasayi_kaydet(durum)
    print(f"Kasa olusturuldu -> {dosya.name}")
    return durum


def mevcut_kasaya_gir(dosya):
    try:
        ayarlar, ham, veri_baslangic = kasa.kasa_bilgisini_oku(dosya)
    except ValueError as hata:
        raise SystemExit(f"Kasa acilamadi: {hata}")

    usb_durum = "USB Acik" if ayarlar["usb_kilidi"] else "USB Kapali"
    print(f"\n--- Kasa Kilitli ({dosya.name} | {usb_durum}) ---")
    if ayarlar.get("kurtarma_var"):
        print("(Kurtarma kodu kullanmak icin parola yerine 'kurtar' yazabilirsin.)")

    max_hak = ayarlar["imha_limiti"] if ayarlar["imha_acik"] else 5
    bekleme_sureleri = [2, 5, 15, 30, 60]
    hata_sayisi = 0

    while hata_sayisi < max_hak:
        parola = getpass.getpass("Ana parola: ")

        # 1) Kurtarma kodu ile giris
        if parola.strip().lower() == "kurtar":
            if not ayarlar.get("kurtarma_var"):
                print("Bu kasada kurtarma kodu tanimli degil.")
                continue

            girilen_kod = input("Kurtarma kodunu gir: ").strip()
            konum = veri_baslangic + kasa.KILIT_BOYUTU
            kurtarma_blogu = ham[konum : konum + kasa.KILIT_BOYUTU]

            try:
                kasa_anahtari = kasa.kurtarma_kilidi_ac(kurtarma_blogu, girilen_kod)
                db, _ = kasa.veritabanini_coz(ham, veri_baslangic, ayarlar, kasa_anahtari)

                print("\nKurtarma kodu kabul edildi! Kod tek seferlik oldugu icin iptal ediliyor.")
                yeni_parola = parola_belirle("Yeni ana parola belirle: ")

                # Kurtarma sonrasi eski USB'ye ulasilamayabilecegi icin USB kilidini kapatiyoruz
                ayarlar["usb_kilidi"] = False
                ayarlar["usb_seri_kilidi"] = False
                ayarlar["usb_canli_kilit"] = False
                ayarlar["kurtarma_var"] = False

                durum = {
                    "kilit": threading.RLock(),
                    "durdur": threading.Event(),
                    "kapandi": False,
                    "parola": yeni_parola,
                    "kasa_anahtari": kasa_anahtari,
                    "kurtarma_blogu": None,
                    "usb_seri": None,
                    "usb_anahtar": None,
                    "ayarlar": ayarlar,
                    "aktif_dosya": dosya,
                    "db": db,
                }
                kasa.kasayi_kaydet(durum)
                print("Kasa yeni parolanla acildi.")
                return durum
            except InvalidTag:
                hata_sayisi += 1
                print(f"Kurtarma kodu yanlis. Kalan hak: {max_hak - hata_sayisi}")

        # 2) Sadece parola ile giris (USB kilidi kapaliysa)
        elif not ayarlar["usb_kilidi"]:
            try:
                kasa_anahtari = kasa.ana_kilidi_ac(ham, veri_baslangic, parola, ayarlar)
                db, k_blogu = kasa.veritabanini_coz(ham, veri_baslangic, ayarlar, kasa_anahtari)
                print("Kasa acildi.")
                return {
                    "kilit": threading.RLock(),
                    "durdur": threading.Event(),
                    "kapandi": False,
                    "parola": parola,
                    "kasa_anahtari": kasa_anahtari,
                    "kurtarma_blogu": k_blogu,
                    "usb_seri": None,
                    "usb_anahtar": None,
                    "ayarlar": ayarlar,
                    "aktif_dosya": dosya,
                    "db": db,
                }
            except InvalidTag:
                hata_sayisi += 1
                print(f"Parola yanlis veya dosya bozulmus. Kalan hak: {max_hak - hata_sayisi}")

        # 3) Parola + USB bellek ile giris
        else:
            usbler = donanim.anahtarli_usbleri_bul()
            if not usbler:
                hata_sayisi += 1
                print(f"Anahtar USB takili degil, kasa acilamaz. Kalan hak: {max_hak - hata_sayisi}")
                if hata_sayisi < max_hak:
                    input("USB'yi takip Enter'a bas...")
            else:
                for usb in usbler:
                    try:
                        kasa_anahtari = kasa.ana_kilidi_ac(
                            ham, veri_baslangic, parola, ayarlar, usb["seri"], usb["anahtar"]
                        )
                        db, k_blogu = kasa.veritabanini_coz(ham, veri_baslangic, ayarlar, kasa_anahtari)
                        print(f"USB dogrulandi ({usb['harf']}:\\ - {usb['seri']}). Kasa acildi.")
                        return {
                            "kilit": threading.RLock(),
                            "durdur": threading.Event(),
                            "kapandi": False,
                            "parola": parola,
                            "kasa_anahtari": kasa_anahtari,
                            "kurtarma_blogu": k_blogu,
                            "usb_seri": usb["seri"],
                            "usb_anahtar": usb["anahtar"],
                            "ayarlar": ayarlar,
                            "aktif_dosya": dosya,
                            "db": db,
                        }
                    except InvalidTag:
                        continue

                hata_sayisi += 1
                print(f"Parola yanlis veya yanlis USB takili. Kalan hak: {max_hak - hata_sayisi}")

        # Hak bittiyse kendi kendini imha kontrolu
        if hata_sayisi >= max_hak:
            if ayarlar["imha_acik"]:
                kasa.kasayi_imha_et(dosya)
                raise SystemExit(f"{max_hak} hatali giris yapildi. '{dosya.name}' kalici olarak imha edildi!")
            break

        # Kaba kuvvet gecikmesi aciksa her hatada daha uzun beklet
        if ayarlar["gecikme_acik"]:
            sure = bekleme_sureleri[min(hata_sayisi - 1, len(bekleme_sureleri) - 1)]
            print(f"Cok fazla deneme, {sure} saniye bekleniyor...")
            time.sleep(sure)

    raise SystemExit("Giris basarisiz, program kapatildi.")


def kayitlari_goster(satirlar, maskele):
    if not satirlar:
        print("Kayit bulunamadi.")
        return

    print(f"\n{'ID':<4} {'Platform':<16} {'Kullanici':<22} {'Sifre':<18} {'2FA':<5} {'Not'}")
    print("-" * 82)
    for s in satirlar:
        sifre_yazi = ("*" * min(len(s["sifre"]), 10)) if maskele else s["sifre"]
        iki_fa = "Var" if (s["totp_kod"] or "").strip() else "-"
        print(f"{s['id']:<4} {s['platform'][:15]:<16} {s['kullanici_adi'][:21]:<22} {sifre_yazi[:17]:<18} {iki_fa:<5} {s['notlar']}")


def ayarlar_menusu(durum):
    ayarlar = durum["ayarlar"]

    while True:
        mod_ad = kasa.GIZLEME_MODLARI[ayarlar["gizleme_modu"]]["ad"]
        print("\n--- Ayarlar ---")
        print(f" 1) USB Donanim Kilidi       : {'Acik' if ayarlar['usb_kilidi'] else 'Kapali'}")
        print(f" 2) USB Seri No Korumasi     : {'Acik' if ayarlar['usb_seri_kilidi'] else 'Kapali'}")
        print(f" 3) Canli USB Cikarma Kilidi : {'Acik' if ayarlar['usb_canli_kilit'] else 'Kapali'}")
        print(f" 4) Bozuk Dosya Modu         : {mod_ad}")
        print(f" 5) Kayit Zamani             : {'Her islemde' if ayarlar['anlik_kayit'] else 'Cikista'}")
        print(f" 6) Listede Sifre Maskele    : {'Acik' if ayarlar['sifre_maskele'] else 'Kapali'}")
        print(f" 7) Kaba Kuvvet Gecikmesi    : {'Acik' if ayarlar['gecikme_acik'] else 'Kapali'}")
        print(f" 8) Kendi Kendini Imha       : {'Acik (' + str(ayarlar['imha_limiti']) + ' hata)' if ayarlar['imha_acik'] else 'Kapali'}")
        print(f" 9) Kurtarma Kodu            : {'Var' if ayarlar['kurtarma_var'] else 'Yok'}")
        print(f"10) Otomatik Pano Temizleme  : {'Acik (' + str(ayarlar['pano_suresi']) + ' sn)' if ayarlar['pano_temizle'] else 'Kapali'}")
        print("11) Ana parolayi degistir")
        print(" 0) Geri don")

        sec = input("Secimin: ").strip()

        if sec == "1":
            if ayarlar["usb_kilidi"]:
                if input("USB kilidi kapatilsin mi? (e/h): ").strip().lower() == "e":
                    with durum["kilit"]:
                        ayarlar["usb_kilidi"] = False
                        ayarlar["usb_seri_kilidi"] = False
                        ayarlar["usb_canli_kilit"] = False
                        durum["usb_seri"] = None
                        durum["usb_anahtar"] = None
                        kasa.kasayi_kaydet(durum)
                    print("USB kilidi kapatildi.")
            else:
                secim = donanim.usb_sec_ve_anahtar_yaz()
                if secim:
                    with durum["kilit"]:
                        durum["usb_seri"], durum["usb_anahtar"], surucu = secim
                        ayarlar["usb_kilidi"] = True
                        ayarlar["usb_seri_kilidi"] = True
                        ayarlar["usb_canli_kilit"] = True
                        kasa.kasayi_kaydet(durum)
                    print(f"USB kilidi acildi ({surucu}).")

        elif sec == "2":
            if not ayarlar["usb_kilidi"]:
                print("Once USB kilidini acmalisin.")
                continue
            with durum["kilit"]:
                ayarlar["usb_seri_kilidi"] = not ayarlar["usb_seri_kilidi"]
                kasa.kasayi_kaydet(durum)

        elif sec == "3":
            if not ayarlar["usb_kilidi"]:
                print("Once USB kilidini acmalisin.")
                continue
            with durum["kilit"]:
                ayarlar["usb_canli_kilit"] = not ayarlar["usb_canli_kilit"]
                kasa.kasayi_kaydet(durum)

        elif sec == "4":
            yeni_mod = gizleme_modu_sor(ayarlar["gizleme_modu"])
            with durum["kilit"]:
                ayarlar["gizleme_modu"] = yeni_mod
                dosya = kasa.kasayi_kaydet(durum)
            print(f"Yeni dosya adi: {dosya.name}")

        elif sec == "5":
            with durum["kilit"]:
                ayarlar["anlik_kayit"] = not ayarlar["anlik_kayit"]
                kasa.kasayi_kaydet(durum)

        elif sec == "6":
            with durum["kilit"]:
                ayarlar["sifre_maskele"] = not ayarlar["sifre_maskele"]
                kasa.kasayi_kaydet(durum)

        elif sec == "7":
            with durum["kilit"]:
                ayarlar["gecikme_acik"] = not ayarlar["gecikme_acik"]
                kasa.kasayi_kaydet(durum)

        elif sec == "8":
            if ayarlar["imha_acik"]:
                with durum["kilit"]:
                    ayarlar["imha_acik"] = False
                    kasa.kasayi_kaydet(durum)
            else:
                girdi = input("Kac hatada silinsin? (3-10, bos=5): ").strip()
                limit = max(3, min(10, int(girdi))) if girdi.isdigit() else 5
                with durum["kilit"]:
                    ayarlar["imha_acik"] = True
                    ayarlar["imha_limiti"] = limit
                    kasa.kasayi_kaydet(durum)

        elif sec == "9":
            alt = input("Yeni kod uret (y) / Mevcut kodu sil (s): ").strip().lower()
            if alt == "y":
                kod = kasa.kurtarma_kodu_uret()
                with durum["kilit"]:
                    durum["kurtarma_blogu"] = kasa.kurtarma_kilidi_yap(durum["kasa_anahtari"], kod)
                    ayarlar["kurtarma_var"] = True
                    kasa.kasayi_kaydet(durum)
                print(f"\nYeni kurtarma kodun: {kod}")
            elif alt == "s":
                with durum["kilit"]:
                    durum["kurtarma_blogu"] = None
                    ayarlar["kurtarma_var"] = False
                    kasa.kasayi_kaydet(durum)
                print("Kurtarma kodu iptal edildi.")

        elif sec == "10":
            if ayarlar["pano_temizle"]:
                girdi = input("Kapatmak icin 'k', sure degistirmek icin saniye yaz (5-120): ").strip().lower()
                with durum["kilit"]:
                    if girdi == "k":
                        ayarlar["pano_temizle"] = False
                    elif girdi.isdigit():
                        ayarlar["pano_suresi"] = max(5, min(120, int(girdi)))
                    kasa.kasayi_kaydet(durum)
            else:
                girdi = input("Kac saniye sonra temizlensin? (5-120, bos=20): ").strip()
                sure = max(5, min(120, int(girdi))) if girdi.isdigit() else 20
                with durum["kilit"]:
                    ayarlar["pano_temizle"] = True
                    ayarlar["pano_suresi"] = sure
                    kasa.kasayi_kaydet(durum)

        elif sec == "11":
            eski = getpass.getpass("Mevcut parola: ")
            if eski != durum["parola"]:
                print("Mevcut parola yanlis.")
                continue
            yeni = parola_belirle("Yeni ana parola: ")
            with durum["kilit"]:
                durum["parola"] = yeni
                kasa.kasayi_kaydet(durum)
            print("Parola guncellendi.")

        elif sec == "0":
            break


def main():
    try:
        bulunan = kasa.mevcut_kasayi_bul()
        durum = mevcut_kasaya_gir(bulunan[1]) if bulunan else yeni_kasa_kur()
    except KeyboardInterrupt:
        print("\nIptal edildi.")
        return

    # Arka planda USB cikarma kontrolunu baslat (ayar aciksa devreye girer)
    donanim.canli_usb_izleyici_baslat(durum, kasa.kasayi_kaydet)

    db = durum["db"]
    ayarlar = durum["ayarlar"]

    try:
        while True:
            print(f"\n--- Sifre Kasasi ({durum['aktif_dosya'].name}) ---")
            print(" 1) Yeni sifre ekle")
            print(" 2) Kayitlari listele")
            print(" 3) Ara")
            print(" 4) Sifreyi panoya kopyala")
            print(" 5) Canli 2FA (TOTP) kodlari")
            print(" 6) Sifre saglik raporu")
            print(" 7) Kayit guncelle")
            print(" 8) Kayit sil")
            print(" 9) Ayarlar")
            print(" 0) Sifrele ve cik")

            secim = input("Secimin: ").strip()

            if secim == "1":
                platform = input("Platform (orn: GitHub): ").strip()
                kullanici = input("Kullanici adi / e-posta: ").strip()
                if not platform or not kullanici:
                    print("Platform ve kullanici adi bos olamaz.")
                    continue

                sifre = getpass.getpass("Sifre (otomatik uretmek icin bos birak): ").strip()
                if not sifre:
                    sifre = araclar.rastgele_sifre_uret()
                    print(f"Uretilen sifre: {sifre}")

                totp = input("2FA Base32 kodu (istege bagli, bos gec): ").strip()
                if totp:
                    try:
                        kod, kalan = araclar.totp_kod_uret(totp)
                        print(f"2FA gecerli. Su anki kod: {kod} ({kalan} sn)")
                        totp = araclar.totp_temizle(totp)
                    except Exception:
                        print("2FA kodu gecersiz, bos birakildi.")
                        totp = ""

                notlar = input("Not (istege bagli): ").strip()

                with durum["kilit"]:
                    db.execute(
                        "INSERT INTO kayitlar (platform, kullanici_adi, sifre, notlar, totp_kod, tarih) VALUES (?, ?, ?, ?, ?, ?)",
                        (platform, kullanici, sifre, notlar, totp, araclar.simdi()),
                    )
                    if ayarlar["anlik_kayit"]:
                        kasa.kasayi_kaydet(durum)
                print(f"'{platform}' eklendi.")

            elif secim == "2":
                with durum["kilit"]:
                    satirlar = db.execute("SELECT * FROM kayitlar ORDER BY platform COLLATE NOCASE ASC").fetchall()
                maskele = ayarlar["sifre_maskele"]
                if satirlar and maskele:
                    if input("Sifreler acik gorunsun mu? (e/h): ").strip().lower() == "e":
                        maskele = False
                kayitlari_goster(satirlar, maskele)

            elif secim == "3":
                aranan = input("Aranacak kelime: ").strip()
                if not aranan:
                    continue
                desen = f"%{aranan}%"
                with durum["kilit"]:
                    satirlar = db.execute(
                        "SELECT * FROM kayitlar WHERE platform LIKE ? OR kullanici_adi LIKE ?",
                        (desen, desen),
                    ).fetchall()
                kayitlari_goster(satirlar, maskele=False)

            elif secim == "4":
                with durum["kilit"]:
                    satirlar = db.execute("SELECT * FROM kayitlar ORDER BY id ASC").fetchall()
                kayitlari_goster(satirlar, maskele=True)
                if not satirlar:
                    continue

                hedef_id = input("Kopyalanacak kayit ID: ").strip()
                if not hedef_id.isdigit():
                    continue
                with durum["kilit"]:
                    kayit = db.execute("SELECT * FROM kayitlar WHERE id = ?", (int(hedef_id),)).fetchone()
                if not kayit:
                    print("Kayit bulunamadi.")
                    continue

                if donanim.panoya_kopyala(kayit["sifre"], ayarlar["pano_temizle"], ayarlar["pano_suresi"]):
                    ek = f" ({ayarlar['pano_suresi']} sn sonra silinecek)" if ayarlar["pano_temizle"] else ""
                    print(f"'{kayit['platform']}' sifresi panoya kopyalandi{ek}.")
                else:
                    print("Panoya erisilemedi.")

            elif secim == "5":
                with durum["kilit"]:
                    satirlar = db.execute(
                        "SELECT * FROM kayitlar WHERE TRIM(totp_kod) != '' ORDER BY platform COLLATE NOCASE ASC"
                    ).fetchall()
                if not satirlar:
                    print("2FA ekli kayit yok.")
                    continue

                print("\n--- Canli 2FA Kodlari ---")
                kodlar = {}
                for s in satirlar:
                    try:
                        kod, kalan = araclar.totp_kod_uret(s["totp_kod"])
                        kodlar[s["id"]] = (s["platform"], kod)
                        print(f"  #{s['id']} {s['platform']:<16} -> {kod[:3]} {kod[3:]} ({kalan} sn)")
                    except Exception:
                        print(f"  #{s['id']} {s['platform']:<16} -> gecersiz 2FA anahtari")

                sec = input("Panoya kopyalamak istedigin ID (bos = gec): ").strip()
                if sec.isdigit() and int(sec) in kodlar:
                    plat, kod = kodlar[int(sec)]
                    donanim.panoya_kopyala(kod, ayarlar["pano_temizle"], ayarlar["pano_suresi"])
                    print(f"'{plat}' 2FA kodu kopyalandi.")

            elif secim == "6":
                with durum["kilit"]:
                    araclar.saglik_raporu_yazdir(db)

            elif secim == "7":
                with durum["kilit"]:
                    satirlar = db.execute("SELECT * FROM kayitlar ORDER BY id ASC").fetchall()
                kayitlari_goster(satirlar, maskele=True)
                if not satirlar:
                    continue

                hedef_id = input("Guncellenecek ID: ").strip()
                if not hedef_id.isdigit():
                    continue
                with durum["kilit"]:
                    eski = db.execute("SELECT * FROM kayitlar WHERE id = ?", (int(hedef_id),)).fetchone()
                if not eski:
                    print("Kayit bulunamadi.")
                    continue

                yeni_k = input(f"Yeni kullanici ({eski['kullanici_adi']}): ").strip() or eski["kullanici_adi"]
                yeni_s = getpass.getpass("Yeni sifre (degistirmemek icin bos birak): ").strip() or eski["sifre"]
                yeni_t = input("Yeni 2FA kodu (bos=ayni, sil=kaldir): ").strip()
                if yeni_t.lower() == "sil":
                    yeni_t = ""
                elif not yeni_t:
                    yeni_t = eski["totp_kod"] or ""
                else:
                    try:
                        araclar.totp_kod_uret(yeni_t)
                        yeni_t = araclar.totp_temizle(yeni_t)
                    except Exception:
                        print("2FA gecersiz, eskisi korundu.")
                        yeni_t = eski["totp_kod"] or ""
                yeni_n = input(f"Yeni not ({eski['notlar']}): ").strip() or eski["notlar"]

                with durum["kilit"]:
                    db.execute(
                        "UPDATE kayitlar SET kullanici_adi=?, sifre=?, notlar=?, totp_kod=?, tarih=? WHERE id=?",
                        (yeni_k, yeni_s, yeni_n, yeni_t, araclar.simdi(), int(hedef_id)),
                    )
                    if ayarlar["anlik_kayit"]:
                        kasa.kasayi_kaydet(durum)
                print("Guncellendi.")

            elif secim == "8":
                with durum["kilit"]:
                    satirlar = db.execute("SELECT * FROM kayitlar ORDER BY id ASC").fetchall()
                kayitlari_goster(satirlar, maskele=True)
                if not satirlar:
                    continue

                hedef_id = input("Silinecek ID: ").strip()
                if not hedef_id.isdigit():
                    continue
                with durum["kilit"]:
                    cur = db.execute("DELETE FROM kayitlar WHERE id = ?", (int(hedef_id),))
                    if ayarlar["anlik_kayit"]:
                        kasa.kasayi_kaydet(durum)
                print("Silindi." if cur.rowcount else "Kayit bulunamadi.")

            elif secim == "9":
                ayarlar_menusu(durum)

            elif secim == "0":
                break

    except KeyboardInterrupt:
        print("\nProgram durduruldu, kasa kilitleniyor...")
    finally:
        # Nasil cikilirsa cikilsin panoyu sil, veritabanini sifrele ve bellegi kapat
        durum["durdur"].set()
        donanim.pano_temizle()
        with durum["kilit"]:
            if not durum["kapandi"]:
                durum["kapandi"] = True
                dosya = kasa.kasayi_kaydet(durum)
                db.close()
                print(f"Kasa sifrelendi ve kapatildi -> {dosya.name}")


if __name__ == "__main__":
    main()