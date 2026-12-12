# Python Şifre Kasası

Şifreleri çalışma sırasında yalnızca RAM üzerindeki bir SQLite veritabanında tutan, çıkışta ise `AES-256-GCM` ile şifreleyip dışarıdan bakıldığında bozuk bir dosya gibi görünecek şekilde diske kaydeden terminal tabanlı şifre yöneticisi.

## Özellikler

- **RAM İçi Veritabanı:** Kasa açıkken tüm veriler `sqlite3.connect(":memory:")` üzerinde tutulur, diske hiçbir zaman düz metin veritabanı yazılmaz.
- **Bozuk Dosya Gizleme Modları:** Kasa dosyası seçime göre sahte başlık eklenerek `.db` (SQLite), `.png`, `.zip` veya standart `.vault` olarak saklanabilir. Diğer uygulamalar dosyayı açmaya çalıştığında bozuk uyarısı verir.
- **USB Donanım Kilidi (Opsiyonel):** Seçilen USB belleğe 32 baytlık gizli bir anahtar dosyası (`.cyberkey.bin`) yazılır. İstenirse USB birim seri numarasına bağlanarak kopyalama engellenir ve USB çekildiği anda kasayı kilitleyen canlı izleyici açılır.
- **Tek Seferlik Kurtarma Kodu (Opsiyonel):** Parola veya USB kaybolursa kasayı kurtarmak için kullanılır; bir kez kullanıldıktan sonra geçersiz olur.
- **Kaba Kuvvet Koruması ve İmha (Opsiyonel):** Hatalı girişlerde bekleme süresini kademeli artırır. Açık bırakılırsa belirlenen hata sınırında dosya rastgele baytlar ve sıfırlarla ezilerek kalıcı olarak silinir.
- **Otomatik Temizlenen Pano:** Kopyalanan şifre veya 2FA kodu, belirlenen süre dolduğunda panodan otomatik temizlenir.
- **Dahili 2FA (TOTP):** Base32 gizli anahtar eklenen hesaplar için 30 saniyede bir yenilenen 6 haneli doğrulama kodları üretir.
- **Şifre Sağlık Raporu:** Zayıf, tekrar kullanılan veya 90 günden eski şifreleri tespit edip 100 üzerinden puanlar.

Tüm güvenlik özellikleri isteğe bağlıdır; kurulum sırasında veya sonradan **Ayarlar** menüsünden açılıp kapatılabilir.

## Dosya Yapısı

- `main.py` — Kurulum, giriş akışı, ana menü ve ayarlar menüsü
- `kasa.py` — RAM içi SQLite, AES-256-GCM şifreleme, dosya formatı, kurtarma kodu ve güvenli imha
- `donanim.py` — Windows USB bellek algılama, canlı USB çıkarma kilidi ve otomatik pano temizleme
- `araclar.py` — 2FA (TOTP) kod üretici, şifre sağlık analizi ve rastgele şifre üretici

## Güvenlik ve Dosya Mantığı

Kasa dosyası diskte şu düzende saklanır:

`[16 bayt sahte başlık] + [2 bayt ayar uzunluğu] + [ayarlar JSON] + [ana kilit] + [varsa kurtarma kilidi] + [12 bayt nonce] + [şifreli SQLite veritabanı]`

- **Zarf Şifreleme:** Veritabanı rastgele üretilen 256-bit bir kasa anahtarıyla şifrelenir. Bu anahtar da PBKDF2-HMAC-SHA256 (`480.000` iterasyon) kullanılarak ana parola ve (açıksa) USB anahtarıyla sarılır.
- **Bütünlük Koruması (AAD):** Sahte başlık ve ayarlar JSON'ı AES-GCM ek doğrulama verisi olarak bağlanır. Dosyanın başlığı veya ayarları dışarıdan değiştirilirse şifre çözme işlemi otomatik reddedilir.
- **Atomik Kayıt:** Yeni şifreli veri önce `.tmp` dosyasına yazılıp `os.replace` ile kasa dosyasının üzerine taşınır.

## Kurulum ve Çalıştırma

Python **3.11 veya üzeri** gereklidir (`sqlite3` içindeki `serialize`/`deserialize` desteği için).

```bash
git clone [https://github.com/tmertarin/](https://github.com/tmertarin/)SifreKasasi.git
cd SifreKasasi
pip install -r requirements.txt
python main.py
```
