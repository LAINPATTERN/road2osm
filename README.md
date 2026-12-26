# road2osm

Telefonun GPS, ivmeölçer ve jiroskop kaydından yolun özelliklerini çıkarıp
[OpenStreetMap](https://www.openstreetmap.org) için **öneri** üretmeyi amaçlayan bir deneme projesi.

> **Durum:** Başlangıç aşamasında. Şimdilik yalnızca kayıtları okuyup yolu 100 metrelik parçalara bölüyor; sarsıntı puanı henüz yok. Yapay veriyle denendi, gerçek kayıtla henüz denenmedi.

## Fikir

Sürüş kaydı sinyal işleme (DSP) ve yapay zeka ile incelenir. Uzun vadede çıkarılmak istenenler:

- yol düzgünlüğü
- yol tipi
- tahmini hız
- tümsekler ve çukurlar
- trafik ışıkları ve süreleri

road2osm, OpenStreetMap'e kendiliğinden hiçbir şey yazmaz. Yalnızca öneri üretir; her öneriyi bir insan inceler ve onaylar.

## İlk sürüm: yol düzgünlüğü

1. **Kayıt:** Aynı 3-5 km'lik rota aynı yönde 5 kez geçilir; üçü normal hızda, ikisi trafik elverirse biraz daha yavaş.
2. **Parçalara bölme:** Yol, her geçişte aynı yere denk gelen 100 metrelik parçalara ayrılır. *(yazıldı)*
3. **Sarsıntı puanı:** Her parçaya hıza göre düzeltilmiş bir puan verilir. Çok yavaş geçilen ve telefonun yerinden oynadığı parçalar sayılmaz.
4. **Tutarlılık:** Aynı parçanın geçişler arasında benzer puan alıp almadığına bakılır.
5. **Karşılaştırma:** Puanlar, onları görmeden gözle verilmiş notlarla karşılaştırılır.
6. **Öneri:** Sonuç, OSM'deki [`smoothness`](https://wiki.openstreetmap.org/wiki/Key:smoothness) etiketi için ipucu olur. Bu etiket sarsıntıyı değil, yoldan hangi araçların geçebildiğini anlatır; bu yüzden kararı insan verir.

**Bisiklet:** Ölçüm bisikletle de yapılabilir; ilk sürüm için şart değildir. Bisiklet ve araba aynı yolda farklı sarsıldığı için puanları doğrudan karşılaştırılmaz, araç türü her kayıtta ayrı tutulur.

## Sonrası: makine öğrenmesi

1. **Karşılaştırma ölçüsü:** Yukarıdaki basit sarsıntı puanı. Makine öğrenmesi ancak bundan iyi sonuç verirse kullanılır.
2. **Küçük bir model:** Sarsıntı, hız ve araç türünden, gözle verilen notu tahmin eder. Kendi bilgisayarında çalışır.
3. **Tümseği çukurdan ayırma:** Daha çok örnek toplanınca.

Model, eğitimde hiç görmediği yollarda denenir. Aynı yolun farklı geçişleri hem eğitime hem teste girmez; yoksa model yolu ezberleyip olduğundan iyi görünür. Bu yüzden modele geçmeden önce birkaç farklı yoldan kayıt ve not gerekir.

## Kullanım

Python 3.10 ya da üstü ve numpy gerekir:

```
python -m pip install -r requirements.txt
```

Yapay kayıtlarla denemek için:

```
python -m road2osm ornek
python -m road2osm parcala data/ornek/araba/gecis1 data/ornek/araba/gecis2
```

Kendi kaydın için telefonda [Sensor Logger](https://www.tszheichoi.com/sensorlogger) ile Accelerometer, Gravity, Gyroscope ve Location sensörlerini açıp kaydet, zip olarak dışa aktar. Dosyayı araç türüne göre `data/araba/` ya da `data/bisiklet/` klasörüne koy:

```
python -m road2osm parcala data/araba/gecis1.zip data/araba/gecis2.zip
```

İlk yazılan kayıt referans rota olur, ötekiler ona göre bölünür. Telefonu her seferinde aynı yere, kaymayan bir yüzeye koy.

Testler: `python -m unittest`

## Gizlilik

Ham sürüş kayıtları bu depoya konmaz, çünkü kayıtların başladığı ve bittiği yerler evin konumunu gösterir. Kaydı evden uzakta başlatıp bitirmek en iyisidir. Kayıtlar yerelde `data/` klasöründe tutulur; bu klasör ve yaygın kayıt biçimleri `.gitignore` ile dışarıda bırakılmıştır.

## OpenStreetMap ile ilişkisi

Bu proje OpenStreetMap Foundation'a bağlı değildir ve onun tarafından onaylanmamıştır.

## Lisans

Copyright (C) 2026 Ejderhan Sarp Bayram

Bu proje GNU Genel Kamu Lisansı sürüm 3 (GPL-3.0) ile lisanslanmıştır. Tam metin [LICENSE](LICENSE) dosyasındadır. Kodu ya da değiştirilmiş halini dağıtanlar telif bildirimlerini ve lisans metnini korumak, kaynak kodu da aynı lisansla sunmak zorundadır.
