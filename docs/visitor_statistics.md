# Ziyaretçiler

Üyeler `/statistics/?tab=visitor-trend` adresinde toplu sayıları görür. Sayfa açık ve sekme görünürken bugünün kartları dakikada bir yenilenir. Rapor ve grafik sayfa açıldığında veya filtreler uygulandığında hesaplanır.

## Ölçüm

- Aktif ziyaretçi, son beş dakikada ölçülebilen bir sayfa açan ziyaretçidir. Açık kalmış bir sekme bunun için yeterli değildir.
- Üye tekilliği hesapla, misafir tekilliği 30 gün geçerli imzalı `_visit_token` çereziyle tahmin edilir. Seçili dönemde üyeye bağlanan tarayıcı aynı dönem için ayrıca misafir sayılmaz. Grafik her zaman aralığı için bu hesabı tekrar yapar. Günlerin tekil sayıları toplanarak aylık tekil sayıya ulaşılamaz.
- Bir ziyaret 30 dakika hareketsizlikten sonra, İstanbul saatiyle gece yarısında veya hesaptan çıkınca ya da hesap değişince yenilenir. Aynı tarayıcıdaki devam eden misafir oturumu giriş yapıldığında üye oturumuna dönüşür. Son etkinlik yazmaları 30 saniye arayla sınırlandırılır.
- İlk misafir sayfası, tarayıcının görünür sayfa bildirimi veya çerezli sonraki sayfa ile doğrulanır. JavaScript kapalıyken tek sayfalık ziyaretler kaçabilir. Çerez silme, farklı tarayıcılar, paylaşılan cihazlar ve tanınmayan botlar tahmini etkiler.
- Ölçüm yalnızca başarılı HTML sayfa açılışlarını kapsar. Yönetim ve istatistik sayfaları, bilinen botlar, ön yüklemeler ve DNT ya da GPC tercihi açık istekler dışarıda tutulur.

## Veri ve geçiş

Yeni oturumlar mevcut `VisitSession` tablosunda `v2:` öneki ve rastgele tarayıcı kimliğinin anahtarlı özeti ile ayırt edilir. Üye oturumları hesapla ilişkilidir. Bu ölçüm IP, sayfa adresi veya tarayıcı bilgisini kaydetmez. Çerezin süresinin bitmesi veritabanındaki geçmişi silmez.

Eski `DailyVisitor` kayıtları ayrı bir günlük tabloda gösterilir. Yeni ölçüm ilk oturumla başlar. Öncesi için sıfır değer veya geriye dönük tekil tahmini üretilmez.

Veritabanı şeması, giriş koruması ve Cloudflare ayarlarında değişiklik gerekmez. Yayına alınırsa yeni CSS ve JavaScript dosyaları için `collectstatic` çalıştırılmalı ve web uygulaması yeniden yüklenmelidir.

## Yerel test

`python manage.py test core.test_visitor_statistics core.tests.VisitorTrackingTests`
