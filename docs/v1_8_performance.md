# v1.8 · Mesajlar, arama ve PDF

## Yerel ölçüm

v1.7 (43f8638) ve v1.8 aynı sentetik veriyle SQLite üzerinde ölçüldü. 90 konuşma, 945 mesaj, 1.501 başlık ve 500 entry vardı. Her sayfa için bir ısınma ve bir sorgu sayma isteğinden sonra dokuz Django test istemcisi isteğinin ortancası alındı. Süreler ağ ve tarayıcı maliyetini içermez.

| İşlem | v1.7 | v1.8 | SQL sorguları |
|---|---:|---:|---:|
| Gelen kutusu | 88,17 ms | 9,96 ms | 230 → 11 |
| 55 mesajlı konuşma | 20,15 ms | 12,84 ms | 66 → 11 |
| Yeni mesaj ve liste güncellemesi olmayan sohbet kontrolü | 5,95 ms | 0,80 ms | 5 → 4 |
| Ek başlık sayfası | 2,77 ms | 0,89 ms | 4 → 4 |
| Arama sonuçları | 5,37 ms | 5,10 ms | 10 → 10 |
| Üst çubuk, sıcak önbellek | 0,72 ms | 0,74 ms | 4 → 4 |

- Gelen kutusu konuşmaları veritabanında gruplar ve yalnızca o sayfadaki 20 konuşmanın önizlemesini yükler. Özel mesaj geçmişi eksiksiz gösterilir.
- Açık sohbette mesaj kontrolü 5 saniyede bir sürer. Kullanıcı listesi ilk açılışta, görünür sekmeye dönüşte ve son başarılı güncellemeden en az 25 saniye sonra yenilenir. Liste istenmeyen örnek yanıtta boyut 13.811 bayttan 35 bayta indi. Eski istemciler listeyi almaya devam eder.
- Üst çubuk yalnızca sohbet sayısını 10 saniye önbellekte tutar. Özel mesaj ve bildirim sayıları her istekte güncel okunur.
- Arama için seçilen sütunlar azaltıldı. Arama ve üst çubuk sürelerinde büyük bir fark ölçülmedi.
- PDF dipnotlarında, paketli yazı tipinin desteklediği yüz ifadeleri metin olarak gömülür. Açıkça seçilmiş renkli sunum ve birleşik emojiler korunur. 250 sentetik sayfada dipnot metni kontrolünün Python bellek zirvesi tracemalloc ile 13,8 MiB'den 2,8 MiB'ye düştü. Bu ölçüm PDF üretiminin tamamını kapsamaz.

## Yayına hazırlık

MySQL ayarı yalnızca uygulama bağlantısı için uygulanır. Sunucunun mevcut SQL kipleri korunur. Özel init_command tanımlı bağlantılarda bu komut korunur ve katı kip ayrıca doğrulanmalıdır.

0074 geçişi öncesinde yedeği ve mevcut adres uzunluklarını kontrol edin. Geçiş, 255 karakteri aşan bir başlık adresi varsa sütunu değiştirmeden durur. Böyle bir durumda adresi kesmeden bağlantıları koruyacak bir geçiş planlayın. Yeni başlıklar için otomatik üretilen adresin kökü yine en fazla 250 karakterdir.

Yayın öncesi MySQL test kopyasında 0074 geçişini, Türkçe ve emoji içeren mesaj yazmayı, aynı başlık için benzersiz adres üretmeyi ve geri dönüşü sınayın. Yeni statik dosyaları toplayın. Web uygulaması ile PDF işçisini yeni kodla başlatın.

Mobil doğrulamada uzun kullanıcı adı, kesintisiz metin, klavyeyle açılan sohbet, paneli kapatma, sekme değiştirme ve taslağı koruma davranışlarını kontrol edin.
