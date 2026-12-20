# v1.9 · Özellik ve veri bütünlüğü kontrolü

20 Aralık 2026 · Başlangıç sürümü `1ab56c0` · Yerel Django test istemcisi, SQLite ve Node.js

| Kontrol | v1.8 sonrası başlangıç | v1.9 |
|---|---:|---:|
| Geçen Django testi | 1.016 | 1.037 |
| SQLite'ta atlanan Django testi | 13 | 14 |
| Geçen JavaScript testi | 69 | 71 |
| Başarısız test | 0 | 0 |

Django sistem kontrolü temiz. Model değişikliği veya yeni veritabanı geçişi yok. “Çalışıyor” durumu aşağıda belirtilen yerel senaryoları kapsıyor. Canlı trafik, gerçek kullanıcı verileri ve tarayıcı kullanılmadı.

## Özellikler

| Alan | Durum | Denenen davranış |
|---|---|---|
| Kayıt ve davetiye | Çalışıyor | Davetiyeyi bir kez kullanma, geçersiz kod, hatada kayıtları geri alma |
| Giriş, çıkış ve parola | Çalışıyor | Oturum, giriş sınırlaması, eski parola kaydını güncelleme, yönetici girişi ve oturumu koruyarak parola değiştirme |
| Unutulan parolayı e-postayla sıfırlama | Henüz doğrulanmadı | İncelenen URL tanımlarında ayrı bir sıfırlama akışı bulunmadı. Bu sürümde yeni akış eklenmedi. |
| Ana sayfa, arama ve başlıklar | Çalışıyor | Arama sırası ve sayfalama, “devamını oku”, başlıkta tüm entrylerin sırası ve tekil bağlantıda diğer entrylerin ertelenmesi |
| Alt başlık, taslak ve düzeltme | Çalışıyor | Sahiplik, aynı adlı taslakların ayrılması, yayımlama hatasında taslağı koruma, öneri geçmişi |
| Oylar, kaydetme ve koleksiyonlar | Çalışıyor | Tekrarlı seçim, başka hesaba ait bağlantılar, hatada geri alma ve koleksiyon adlarını metin olarak gösterme |
| Takip ve bildirimler | Çalışıyor | Tekrar takipte tek bildirim, bildirim kaydı başarısızsa takibi geri alma, okunma durumu |
| Mesajlar ve global sohbet | Çalışıyor | Sohbet yönü, sayfalama, okunma imleci, yeni mesajlar ve sabit yükleme yazısının bulunmaması |
| Kaynaklar ve dipnotlar | Çalışıyor | Atıf geçmişi, kaynak numaraları, yinelenen kayıtlar, dipnotların belgeye aktarılması |
| Diyagram ve editör | Çalışıyor | Eski diyagram verileri, çizimler, SVG çıktısı, önizleme, uzun taslaklar ve araç çubuğu |
| PDF, Word, Excel, JSON | Çalışıyor | Seçim, yetki, özel sıralama, dosya içeriği, PDF kuyruğu, süresi dolan işlerin temizliği ve geçersiz filtreyi reddetme |
| Alışkanlık ve para takibi | Çalışıyor | Hesaba özel veri, günlük hedef, hatırlatıcı, gelir ve gider, geçersiz tarih ve tutarda kaydın korunması |
| Devam cetveli | Çalışıyor | Yetki, işaret kaydetme ve yeniden açma, izin aralığı, eksik cetvelde eski kayıtları koruma |
| Diğer araçlar | Çalışıyor | Mantık dersleri ve alıştırmalar, Almanca A1 ve A2 örnek ders ve seviye sınavları, anketler ve kitap seçimi |
| İstatistikler | Çalışıyor | Tekil ziyaretçi, üye ve misafir ayrımı, istatistik okuyucusunu saymama, dönem filtreleri ve sekmeler |
| Yönetim ve moderasyon | Çalışıyor | Üye ve yetkili ayrımı, şikâyet inceleme, yetkisiz güncelleme ve eski kararın yenisini ezmemesi |
| Temalar | Çalışıyor | Tema kaydı, kişisel ayarlar, yazı tipi seçenekleri ve test kapsamındaki renk karşıtlıkları |
| Mobil etkileşim | Henüz doğrulanmadı | Koleksiyonlarda uzun adlar, dar ekran yerleşimi, klavye ve dokunma gerçek cihazda kontrol edilmeli. Node testleri çift dokunma ve başarısız isteği benzetiyor. |
| Eşzamanlı işlemler | Henüz doğrulanmadı | SQLite satır kilidi sunmadığı için oy, davetiye, giriş sınırlaması ve aynı alışkanlığa paralel ilk kayıt testleri atlandı. |
| Üretim yedeğinin geri yüklenmesi | Henüz doğrulanmadı | Yerel örnek geri yüklendi. Gerçek MySQL yedeği ve medya arşivi incelenmedi. |

## Sorunlar ve yapılan değişiklikler

- Para, alışkanlık ve devam cetveli işlemlerinde bazı geçersiz tarihler bugüne yazılabiliyor veya sunucu hatası oluşturabiliyordu. Geçersiz yazma istekleri artık form hatası döndürüyor. Cetvelin tümünü değiştiren işlem eksik bölümleri kabul etmiyor.
- İlk alışkanlık kaydı oluşmadan önce iki işlem aynı başlangıç değerini okuyabiliyordu. Günlük değişiklikte önce alışkanlık satırı kilitleniyor. Kota kontrolünde kullanıcı, izin aralığında cetvel yapılandırması kilitleniyor.
- Eski ve tutarsız ilişkilerde başkasının koleksiyon veya kategori adı gösterilmiyor. Koleksiyon sayfasında kaydetme hatası seçimi koruyor ve yeniden denemeye izin veriyor. Dar ekranda uzun metinler sarılıyor.
- Bozuk dışa aktarma filtresi tüm arşivin indirilmesine veya sunucu hatasına yol açabiliyordu. Hatalı seçim artık 400 yanıtı veriyor. İndirmelerde `private, no-store` korunuyor.
- Temalı 500 veya 502 sayfası oluşturulamazsa veritabanı ve şablon kullanmayan basit bir sayfa aynı hata koduyla dönüyor.
- Yavaş isteklerin izlenmesi iyileştirildi. Önceden belirlenmiş sayfalarda 750 ms ve üzerindeki istekler için görünüm adı, yöntem, toplam süre, CPU süresi, veritabanı süresi ve sorgu sayısı kaydediliyor. Yeni kayıtlar ham adres, hesap adı, başlık değeri, form verisi veya SQL içermiyor. Canlı süre karşılaştırması yapılmadı.

## Tekrar deneme

Yalnızca yerel geliştirme ortamında, üretimden ayrı bir test veritabanıyla çalıştırın.

```bash
python manage.py check
python manage.py makemigrations --check --dry-run
python manage.py test --noinput
node --test tests/js/*.test.cjs
python tests/restore_drill.py
```

Geri yükleme provası geçici bir dizinde boş SQLite veritabanı oluşturur. Örnek üyeler, başlık, entry, özel mesaj, koleksiyon bağlantısı ve profil görseli ekler. Sıkıştırılmış kopyayı başka bir dizine açar. Şemayı, kayıtları, yabancı anahtarları ve görselin baytlarını karşılaştırır. Çıkışta geçici verileri temizler.

## Yayın öncesi açık kontroller

1. Üretimden bağımsız, satır kilitlemeyi destekleyen bir MySQL test veritabanında atlanan 14 testi çalıştırın.
2. Üretim yedeğini izole bir MySQL örneğine geri yükleyin. Özgün veritabanına yazma izni olmayan bir ortam kullanın. Tablo ve kayıt sayılarını, örnek ilişkileri ve ayrı medya yedeğini kontrol edin.
3. Dar ekranda uzun koleksiyon adıyla seçim, kaydetme ve tekrar deneme akışını kontrol edin. Sanal klavye açıkken sohbeti kapatmayı ve başka sayfaya geçmeyi deneyin. Masaüstünde klavye odağını ve Escape ile kapatmayı doğrulayın.
