# v1.2 · İçerik ve profil sayfaları

13 Aralık 2026 · Yerel doğrulama. [İstatistik sekmeleri](v1_2_statistics.md) aynı sürümün ilk bölümüdür. Bu çalışma ziyaret sayım koşullarını değiştirmez.

## Yerel karşılaştırma

Django test istemcisi ve SQLite üzerinde oturum açmış aynı örnek kullanıcı, aynı rastgele seçim ve aynı içerikle ölçüm yapıldı. İlk ısınma isteğinden sonra beş isteğin ortanca süresi ve son isteğin sorgu sayısı kullanıldı. Veri kümesinde 300 başlık, 3.070 yanıt, 120 kaynak, 95 başlangıç sorusu ve 1.200 kaydedilmiş öğe vardı. Ölçülen başlığın 80 yanıtından 70'inde kaynak ve başka bir başlığa bağlantı bulunuyordu. Süreler tarayıcı ve ağı içermez. Canlı sunucuda farklı sonuçlar alınabilir.

| Sayfa | Önceki sorgu | Yeni sorgu | Önceki süre (ms) | Yeni süre (ms) |
| --- | ---: | ---: | ---: | ---: |
| Ana sayfa | 14 | 14 | 13,8 | 14,3 |
| Soru, ilk sayfa | 24 | 21 | 18,8 | 18,7 |
| Tek entry | 234 | 24 | 102,9 | 77,6 |
| Profil, girdiler | 32 | 13 | 12,4 | 10,7 |
| Profil, kaydedilenler | 12 | 12 | 34,3 | 7,7 |
| Profil, kelimeler | 28 | 21 | 10,7 | 7,5 |

- Ana sayfada belirgin bir süre kazancı ölçülmedi. Önbellekteki uzun kartlar yeniden kısaltılmıyor. Takip filtresi artık başlıkları yanıt sayısı kadar çoğaltıp tekilleştirmiyor. Başlangıç sorularında yalnız ilgili kullanıcının alt başlıkları hesaplanıyor.
- Soru ve entry sayfalarında kaynakça ve metin içindeki bağlantılar toplu yükleniyor. Büyük bağlantı listeleri küçük gruplara ayrılıyor. Tek entry sayfası mevcut göster/gizle davranışını koruyor. Gizlenen yanıtlar hâlâ HTML içinde gönderildiğinden çok uzun tartışmalarda yanıt boyutu büyümeye devam eder.
- Profillerde kaydedilenler, silinmiş ve desteklenmeyen kayıtlar elendikten sonra sayfalanıyor. Yalnızca o sayfadaki en fazla beş öğenin ayrıntıları getiriliyor. Kelime hesaplamasında metinler parça parça okunuyor. Kaynaklar kullanım sayısına göre sıralanırken yalnızca görünür kayıtların ayrıntıları yükleniyor.
- `core.0072_saved_item_query_indexes` yalnız `core_saveditem` tablosuna iki indeks ekler. SQLite sorgu planında hedefe göre sayım için `saved_target_idx`, kullanıcı ve kayıt tarihine göre sayfalama için `saved_user_time_idx` kullanıldı. Ölçülen iki sorgudaki geçici gruplama ve sıralama adımları kalktı.

## Testler

Django sistem kontrolü ve migrasyon tutarlılığı geçti. SQLite üzerinde 965 testin 952'si geçti. Satır kilitleme gerektiren 13 test atlandı. MySQL 8.0.46 üzerinde bu 13 test ve sayfalarla ilgili 103 test geçti. Mevcut `Question.slug` uzunluğu için `mysql.W003` uyarısı sürüyor.

Varsayılan macOS ortamında PDFium örnek dipnottaki emojiyi okuyamadığında uyumluluk okuyucusu devreye girdi ve önceki sürümde de görülen PDF hız testi hatası oluştu. Tam başarılı SQLite koşusunda yalnız test sürecine geçici bir Fontconfig dosyası verildi. Uygulamanın PDF kodu ve sistem fontları değişmedi. Proje dizininde aynı koşuyu tekrarlamak için etkin sanal ortamda şu komutlar kullanılabilir.

```bash
(
set -e
fontdir="$(mktemp -d)"
printf '<fontconfig><dir>%s/static/fonts</dir><cachedir>%s/cache</cachedir></fontconfig>\n' "$PWD" "$fontdir" > "$fontdir/fonts.conf"
FONTCONFIG_FILE="$fontdir/fonts.conf" python manage.py test
)
```

## Yedek ve geri yükleme

Yerel MySQL 8.0.46 örneğinde 0072 migrasyonu veri varken geri alındı ve yeniden uygulandı. 71 tablo, 80 yanıt, 80 kayıt, Türkçe metin ve emoji içeren sentetik veritabanı `mysqldump --single-transaction --no-tablespaces --set-gtid-purged=OFF --skip-comments --order-by-primary --hex-blob --default-character-set=utf8mb4` ile dışa aktarıldı. Sıkıştırma testi geçti. Döküm aynı geçici sunucudaki ayrı ve boş bir veritabanına yüklendi. Aynı seçeneklerle alınan ikinci döküm ilk dökümle bayt bayt eşleşti. Geri yüklenen kopyada migrasyon kontrolü ve altı sayfanın açılışı başarılıydı. Geçici sunucu kapatıldı.

### PythonAnywhere'de yayın öncesi salt okunur kontrol

Bu kontrol henüz canlı yedekte çalıştırılmadı. Aşağıdaki komut en son standart `.sql` veya `.sql.gz` dosyasının zamanını, okunabilirliğini ve beklenen tablo ve veri işaretlerini kontrol eder. Günlük iş için 30 saat tolerans kullanılır. Döküm içeriğini yazdırmaz ve SQL çalıştırmaz. Farklı bir döküm biçimi kullanılıyorsa kontrol buna göre uyarlanmalıdır. Gerçek geri yüklenebilirliği sınamak için yedeğin yetkili ve yalıtılmış bir ortamda yeni boş bir veritabanına yüklenmesi gerekir. Kullanıcıların yüklediği medya dosyaları MySQL yedeğinin dışında tutulur ve ayrıca kontrol edilmelidir.

```bash
python3 - <<'PY'
from pathlib import Path
from datetime import datetime, timezone, timedelta
import gzip
import re

folder = Path.home() / "backups" / "mysql"
files = [p for p in folder.iterdir() if p.is_file() and p.name.endswith((".sql", ".sql.gz"))]
if not files:
    raise SystemExit("SQL veya SQL.GZ yedeği bulunamadı.")
path = max(files, key=lambda p: p.stat().st_mtime)
before = path.stat()
stamp = datetime.fromtimestamp(before.st_mtime, timezone.utc)
print("En yeni yedek (UTC)", stamp.isoformat(), "Bayt", before.st_size)
if not timedelta(0) <= datetime.now(timezone.utc) - stamp <= timedelta(hours=30):
    raise SystemExit("Yedek tarihi beklenen aralıkta değil.")
tables = set()
rows = set()
reader = gzip.open if path.suffix == ".gz" else open
with reader(path, "rb") as src:
    for line in src:
        match = re.match(rb"CREATE TABLE (?:IF NOT EXISTS )?`?([a-zA-Z0-9_]+)", line)
        if match:
            tables.add(match.group(1))
        match = re.match(rb"INSERT INTO `?([a-zA-Z0-9_]+)", line)
        if match:
            rows.add(match.group(1))
if path.stat().st_mtime_ns != before.st_mtime_ns:
    raise SystemExit("Kontrol sırasında dosya değişti. Yedekleme bitince tekrar deneyin.")
if not {b"django_migrations", b"auth_user", b"core_answer", b"core_question", b"core_saveditem"} <= tables:
    raise SystemExit("Beklenen tabloları doğrulayamadım. Döküm biçimini kontrol edin.")
if not {b"auth_user", b"core_question", b"core_answer"} <= rows:
    raise SystemExit("Beklenen veri satırlarını doğrulayamadım. Döküm biçimini kontrol edin.")
print("Dosya kontrolü geçti. Tablo sayısı", len(tables))
PY
```

### Yayın sırası

1. Güncel yedeği ve geri dönüş için çalışan sürümün kimliğini kontrol et. Büyük tablolarda indeks oluşturma zaman alabileceği için düşük trafik saatini seç.
2. Sürüm ana dala alındıktan sonra sunucuda temiz çalışma dizininde `git pull --ff-only origin main` kullan. Uygulamanın sanal ortamıyla `python manage.py migrate --plan` çıktısında beklenen 0072 işlemini doğrula.
3. `python manage.py migrate --noinput`, `python manage.py migrate --check` ve `python manage.py check --deploy` çalıştır. Başarılıysa Web Reload yap. Ana sayfa, soru, entry, profil, kaydedilenler ve istatistikleri kontrol et.
4. Bu iki indeks eklemeli olduğu için uygulama geri alınırsa eski sürümle kalabilirler. İndeksleri de geri almak gerekirse 0072 kodu hâlâ kurulu iken `python manage.py migrate core 0071 --plan` ile sadece 0072'nin geri alınacağını kontrol et. Önce yerelde denenen bu adımın üretimdeki kilit ve süre etkisini ayrıca değerlendir.
