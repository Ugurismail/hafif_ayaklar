# v1.7 · Giriş ve site istatistikleri

## Kapsam

- Canlıdaki Argon2id ayarları, giriş deneme sınırları, oturum süresi ve Cloudflare ayarları korunur.
- JavaScript destekli formdan ana sayfaya girişte son 500 entry arasından en fazla 20 kart bir kez seçilir. İlk dört kart HTML ile gelir. Kalanlar aynı kullanıcı için beş dakika geçerli imzalı seçimle tek ek istekte yüklenir. Bu istek yeni ziyaret sayılmaz. Bağlantı kesilirse “Tekrar dene” aynı kartları getirir. Süre dolarsa yenileme bağlantısı normal ana sayfayı açar. Diğer yönlendirmeler, başlıklar ve JavaScript kapalı girişler aynı şekilde çalışır.
- Kelime Analizi ve Genel, bir veritabanı özetini paylaşır. Arama ve filtre değerleri bu özete yazılmaz. Yeni başlık ve entryler için yalnızca son kayıttan sonraki metinler işlenir. Başlıkların ve entrylerin kelime sayıları ayrı tutulur. Eşit sıklıktaki sözcükler için tam sayımdaki gibi önce başlıklar dikkate alınır.
- Düzenleme, silme, toplu yazma veya eski kimlikle ekleme sonrasında ilk ilgili istek tam sayım yapar. Eşzamanlı değişiklik sırasında geçersizleşen özet kaydedilmez. Doğrudan SQL ile içerik değiştirirseniz özet komutunu yeniden çalıştırın.

## Yerel ölçüm

Karşılaştırmada 6af2e00 ve v1.7 için aynı SQLite verisinin ayrı kopyaları kullanıldı. 300 başlık, 3.070 entry ve 338.300 kelime vardı. İlk istek sonrası dokuz ölçümün ortancası alındı. Her giriş öncesi kart önbelleği boşaltıldı. Süreler Django uygulamasına aittir. Ağ ve tarayıcı sürelerini içermez.

| Ölçüm | 6af2e00 | v1.7 |
| --- | ---: | ---: |
| Giriş formu POST | 37,6 ms | 39,0 ms |
| Giriş sonrası ilk HTML | 34,9 ms | 13,8 ms |
| İlk HTML, sıkıştırılmamış | 234.099 bayt | 112.100 bayt |
| Kalan kartlar | — | 24,7 ms |
| Kelime Analizi | 56,7 ms | 2,7 ms |
| Genel | 46,5 ms | 3,7 ms |

İlk dört kart daha erken okunabilir. Tüm kartların gelmesi ayrıca ağ süresi gerektirir. İlk özetin oluşturulduğu Kelime Analizi isteği 66,2 ms sürdü. Hazır özetin etkisini değerlendirirken bu ilk isteği ayrıca ölçün.

## Tarayıcı kontrolleri

- Mobilde ek isteği engelleyin. Dört kart görünmeli. Bağlantıyı açıp “Tekrar dene” seçeneğine basın. Yeterli veri varsa toplam 20 farklı kart gelmeli. Geç yüklenen bir kartta “Tümünü Göster”, üç nokta menüsü ve metinden tekil entry’ye geçişi kontrol edin.
- Masaüstünde geç gelen kartlarda oy verin, koleksiyona kaydedin, sayfayı yenileyin ve sohbeti açıp kapatın. Yenilemede ve JavaScript kapalıyken kartlar tek yanıtta gelmeli.
- Her istatistik sekmesini ayrı açın. Ziyaret sayısının bu gezintilerden etkilenmediğini kontrol edin.

## PythonAnywhere

Kodu güncelledikten sonra Web Reload öncesi proje dizininde aşağıdaki komutları çalıştırın. 0073 yalnızca yeni özet tablosunu oluşturur.

```bash
v="$HOME/.virtualenvs/hafifAyaklar-v11/bin/python"
"$v" manage.py migrate core 0073_site_word_snapshot --noinput &&
"$v" manage.py check --deploy --fail-level WARNING &&
"$v" manage.py collectstatic --noinput
```

Reload sonrasında eski çalışanların yazdığı son içerikleri de dahil etmek için bir defa özet hazırlayın.

```bash
"$v" manage.py rebuild_word_statistics
```

Giriş yapın ve Site İstatistikleri bölümünü açın. Uygulama süresi 750 ms ve üzerindeki isteklerde toplam süre, işlemci, SQL, sorgu sayısı ve başarılı girişlerde form doğrulama süresi kayda geçer. Süreler kısmen örtüşür, toplanmaz. Adres, kullanıcı adı, form içeriği, çerez ve başlık değerleri bu kayıtlara yazılmaz.

```bash
grep -hE 'Slow (view|login) ' /var/log/hafifayaklar.com.{error,server}.log | sort | tail -15
```

Geri dönüş gerekirse 6af2e00 sürümünü yükleyin, statik dosyaları toplayın ve Web Reload yapın. Yeni tabloyu silmek gerekmez. Daha sonra bu sürüme geri dönünce özeti yeniden oluşturun.
