# v1.9.1–v1.9.4 · Kararlılık kontrolü

Karşılaştırma için canlıdaki `890d2df` sürümü esas alındı. Yerel testler `9601b42` koduyla, ayrı bir SQLite veritabanında ve örnek hesaplarla yapıldı. Bu kayıt canlıya çıkış onayı içermez.

## v1.9.1 · PDF ve giriş

İlk canlı PDF işi dosya üretmeden hata verdi. İkinci iş indirildi. Daha sonra temizlik sorgusu öncesinde MySQL sunucu adının çözülemediği görüldü. İlk işin aynı nedenle başarısız olduğu kesinleşmedi.

PDF işçisi ve belgeyi üreten alt süreç, sorgu göndermeden önce bağlantıyı açar. Yalnızca MySQL 2005 hatasında 1, 2, 4 ve 8 saniye bekleyerek en fazla dört kez daha dener. Başlamış bir sorgu veya PDF üretimi yeniden yürütülmez. Kalıcı bağlantı sorunu hata olarak bildirilir.

Canlıdaki tek yavaş giriş örneğinde 4.926 ms toplam sürenin 4.740 ms’si kimlik doğrulamada geçti. Web işçisi Argon2 kütüphanesini başlarken yükler. Giriş formu yanıt beklerken ikinci gönderimi engeller. Geri dönüldüğünde veya 15 saniye sonunda yeniden denemeye izin verir. Parola maliyetleri, giriş sınırlaması ve oturum davranışı korunur.

Yavaş ve başarılı site girişlerinde sunucu günlüğündeki `Slow login` satırı, desteklenen doğrulamanın süresini `login-verify`, yeni Argon2 kaydı üretildiyse bunun süresini `login-encode` olarak gösterir. Bunlar `login-auth` süresinin parçalarıdır. İki değer de yanıt başlığına eklenmez. Kullanıcı adı, parola, parola özeti ve oturum anahtarı bu ölçümlere yazılmaz.

Örnek eski hesapla yerel doğrulama ilk girişte 116 ms, sonraki üç girişte yaklaşık 33 ms sürdü. Bu iki durum arasındaki fark, canlıda sağlanan bir hız kazancı olarak yorumlanamaz.

## v1.9.2 · Dar ekranlar

- Tek sütunlu ana sayfada orta ve sağ sütunlar sayfayla birlikte kayar. Başlık listesinin kendi kaydırması korunur.
- Profil tanımları, profil kaynakları, kaynak istatistikleri ve IAT sıralaması genişlediğinde tablo kendi bölgesi içinde kayar.
- Sayfa numaraları satır kırabilir. Entry işlemlerinin, pencere kapatma düğmelerinin ve sayfalama bağlantılarının dokunma alanları genişletildi.
- Bootstrap pencereleri açıkken sanal klavye için görünür alan izlenir. Yakınlaştırma sırasında ve pencere kapandığında geçici ölçüler kaldırılır. Global sohbet kendi ekran yönetimini kullanmaya devam eder.
- Harita filtrelerinin açık veya kapalı olduğu yardımcı teknolojilere bildirilir. Kapalı filtreler klavye odağından çıkarılır.

## v1.9.3 · Kod temizliği

Eski bildirim sorgusunu içeren `message_notifications.js` ve kullanılmayan `utils.js` için uygulamada çağrı bulunmadı. İki dosya kaldırıldı. Bildirim sayıları `navbar_status.js` üzerinden güncellenmeye devam eder. Profildeki yinelenen HTML kaçış işlevi ortak `base.js` işlevini kullanır. Eski sol menü, oy düğmesi ve profil stilleri temizlendi.

`python tests/asset_audit.py` yerel dosya başvurularını ve CSS sözdizimini kontrol eder. Dinamik sınıfların ekranda kullanılıp kullanılmadığını belirlemez. Tek başına tarama sonucuyla dinamik sınıfları silmeyin.

## v1.9.4 · Yerel sonuçlar

| Deneme | Sonuç |
|---|---|
| Django | 1.041 geçti, satır kilidi gerektiren 14 test SQLite nedeniyle atlandı |
| JavaScript | 74 geçti, tüm yerel JS dosyalarının sözdizimi kontrol edildi |
| Statik dosyalar | 36 JS, 21 CSS ve 1 HTML dosyasına başvuru bulundu. Statik dosya toplama başarılı |
| Sistem ve modeller | Sistem kontrolü temiz, yeni veritabanı geçişi yok |
| Geri yükleme | Geçici SQLite şeması, kayıtlar, ilişkiler ve örnek medya doğrulandı |
| PDF üretimi | Ayrı işçi ile iki ardışık indirme başarılı. Ayrı geçici kopyada ana süreç ve iki alt sürecin ilk bağlantısında 2005 hatası taklit edildi. İki indirme de başarılı oldu. Dört dosyada da örnek metin doğrulandı |

[Temel test komutları ve açık kontroller](v1_9_quality.md#tekrar-deneme) geçerli. Canlı veritabanı yedeğiyle geri yükleme ve MySQL kilit denemeleri yapılmadı.

## Yayında doğrulanacaklar

1. Güncel statik dosyaları toplayın. Web uygulamasını yeniden yükleyin. Kuyruk boşken PDF için Always-on görevini de yeniden başlatın.
2. Önce ve sonra aynı hesapla yapılan girişleri karşılaştırın. İlk parola güncellemesini tekrarlanan girişlerden ayrı değerlendirin. İki tek entry PDF dosyasını sırasıyla üretip açın.
3. Küçük telefonda ve yatay konumda ana sayfa, başlıklar, tablolar, harita, koleksiyon, alışkanlık ve PDF pencerelerini deneyin. Klavye açıkken kaydetme ve kapatma düğmelerinin erişilebilirliğini, yakınlaştırmayı ve global sohbet kapandıktan sonra sayfa geçişini kontrol edin. Masaüstünde klavye ve Escape davranışına bakın.
