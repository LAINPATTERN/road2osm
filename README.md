# road2osm

Telefonun GPS, ivmeölçer ve jiroskop kaydından yolun özelliklerini çıkarıp
[OpenStreetMap](https://www.openstreetmap.org) için **öneri** üretmeyi amaçlayan bir deneme projesi.

> **Durum:** Başlangıç aşamasında. Henüz çalışan kod yok.

## Fikir

Sürüş kaydı sinyal işleme (DSP) ve yapay zeka ile incelenir. Uzun vadede çıkarılmak istenenler:

- yol tipi
- tahmini hız
- tümsekler
- trafik ışıkları ve süreleri

road2osm, OpenStreetMap'e kendiliğinden hiçbir şey yazmaz. Yalnızca öneri üretir; her öneriyi bir insan inceler ve onaylar.

## Düşünülen ilk sürüm

Yalnızca tümsekler: aynı 3-5 km'lik rota birkaç kez geçilir, kayıtlardan tümsekler bulunur ve gerçekte var olanların kaçının bulunduğu ölçülür.

## Gizlilik

Ham sürüş kayıtları bu depoya konmaz, çünkü kayıtların başladığı ve bittiği yerler evin konumunu gösterir. Kayıtlar yerelde `data/` klasöründe tutulur; bu klasör ve yaygın kayıt biçimleri `.gitignore` ile dışarıda bırakılmıştır.

## OpenStreetMap ile ilişkisi

Bu proje OpenStreetMap Foundation'a bağlı değildir ve onun tarafından onaylanmamıştır.

## Lisans

Copyright (C) 2026 Ejderhan Sarp Bayram

Bu proje GNU Genel Kamu Lisansı sürüm 3 (GPL-3.0) ile lisanslanmıştır. Tam metin [LICENSE](LICENSE) dosyasındadır. Kodu ya da değiştirilmiş halini dağıtanlar telif bildirimlerini ve lisans metnini korumak, kaynak kodu da aynı lisansla sunmak zorundadır.
