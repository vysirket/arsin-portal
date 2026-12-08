"""Sayfa yardımları: her sayfa şablonu için numaralı açıklamalar.

Her öğe: (css seçici, içinde geçmesi gereken metin ya da "", başlık, açıklama).
Yardım ekranı sayfanın canlı hâlini gösterir; seçiciyle bulunan öğenin üzerine numara konur.
O kayıtta görünmeyen öğeler (yetki ya da duruma bağlı) listede soluk gösterilir.
"""

O = tuple  # okunabilirlik için

YARDIM: dict[str, dict] = {
    # ---------------- Yatırımcı portalı ----------------
    "ozet": {"baslik": "Bölge özeti", "ozet": "Portala girişte açılan ana ekran. Bölgenin güncel durumunu ve sizi bekleyen işleri tek bakışta gösterir.", "ogeler": [
        O(("a.btn", "Yeni firma", "Yeni firma", "Bölgeye yeni bir firma kaydı açar.")),
        O((".grid.g4 .kpi", "Firma", "Özet kutuları", "Firma, parsel, arsa alanı ve istihdam toplamları. Firma ve parsel kutusuna tıklayınca ilgili listeye gider.")),
        O(("h2", "İdari İşler", "İdari İşler özeti", "Onayınızı bekleyen izinler, bugün izinde olanlar ve sözleşme / ödeme hatırlatmaları.")),
        O(("h2", "Firma durumu", "Firma durumu ve sektörler", "Üretimde / durmuş firma oranı ve sektörlere göre dağılım.")),
        O(("h2", "Takip gerektirenler", "Takip gerektirenler", "Ruhsatı eksik, imara aykırı ya da uzun süredir güncellenmemiş kayıtlar. Tıklayınca listesi açılır.")),
        O(("h2", "Son güncellenenler", "Son güncellenenler", "En son değiştirilen firma kayıtları ve kimin değiştirdiği.")),
    ]},
    "firmalar": {"baslik": "Firmalar", "ozet": "Bölgedeki tüm firmaların listesi; arama, süzme ve Excel'e aktarma.", "ogeler": [
        O((".filters", "", "Arama ve süzgeçler", "Unvan / kişi / telefonla arayın; durum, sektör, malik-kiracı ve eksik belgeye göre süzün.")),
        O(("a.btn", "Excel", "Excel", "Ekrandaki süzülmüş listeyi Excel dosyası olarak indirir.")),
        O(("a.btn", "Yeni firma", "Yeni firma", "Yeni firma kaydı açar.")),
        O((".t", "", "Firma listesi", "Firma adına tıklayınca firma kartı açılır.")),
    ]},
    "firma": {"baslik": "Firma kartı", "ozet": "Bir firmanın tüm bilgileri: iletişim, parseller, ruhsatlar, istihdam, dış ticaret ve yıllara göre veriler.", "ogeler": [
        O(("a.btn", "Düzenle", "Düzenle", "Firma bilgilerini değiştirme ekranını açar. Her değişiklik kayıt geçmişine yazılır.")),
        O(("h2", "Firma bilgileri", "Firma bilgileri", "İletişim, vergi, NACE ve sicil bilgileri.")),
        O(("h2", "Parseller", "Parseller", "Firmanın kullandığı parseller; buradan parsel eklenip düzenlenebilir.")),
        O(("h2", "Yıllara göre", "Yıllara göre veriler", "Çalışan, ihracat gibi yıllık değerler ve grafiği; yeni yıl verisi buradan girilir.")),
        O(("h2", "Ruhsat", "Ruhsat ve izinler", "Yapı ruhsatı, iskân, işyeri açma ve çevre izinlerinin durumu.")),
    ]},
    "firma_duzenle": {"baslik": "Firma düzenleme", "ozet": "Firma bilgilerini değiştirme ekranı.", "ogeler": [
        O(("h2", "Genel", "Genel bilgiler", "Unvan, durum, sektör ve üretim konusu.")),
        O(("h2", "Yetkililer", "Yetkililer", "Firma yetkilileri; satırı silmek için adı boşaltın.")),
        O((".savebar", "", "Kaydet", "Değişiklikleri kaydeder; eski değerler firma kartındaki geçmişte saklanır.")),
    ]},
    "parseller": {"baslik": "Parseller", "ozet": "Bölgedeki parsellerin listesi, sahiplik ve kullanım bilgileri.", "ogeler": [
        O((".filters", "", "Süzgeçler", "Ada / parsel, firma ya da kullanım durumuna göre süzün.")),
        O(("a.btn", "Excel", "Excel", "Listeyi Excel olarak indirir.")),
        O((".t", "", "Parsel listesi", "Firma adına tıklayınca firmanın kartı açılır.")),
    ]},
    "rehber": {"baslik": "Rehber", "ozet": "Protokol, basın, yönetim kurulu, kurumlar ve telefon rehberi.", "ogeler": [
        O((".filters", "", "Grup ve arama", "Rehber grubunu seçin ya da ad / kurum arayın.")),
        O(("a.btn", "Excel", "Excel", "Seçili listeyi Excel olarak indirir.")),
    ]},
    "raporlar": {"baslik": "Hazır listeler", "ozet": "Access'teki raporların karşılığı olan hazır listeler.", "ogeler": [
        O(("a.btn", "Aç", "Listeyi aç", "Listeyi ekranda açar; oradan yazdırabilir ya da PDF alabilirsiniz.")),
        O(("a.btn", "Excel", "Excel", "Listeyi Excel olarak indirir.")),
    ]},
    "etiketler": {"baslik": "Etiket baskısı", "ozet": "Firma ve kurumlar için adres etiketi basma.", "ogeler": [
        O(("h2", "Kime", "Kime basılacak?", "Etiket basılacak grubu seçin (tüm firmalar, üretimdekiler, protokol…).")),
        O(("form.card", "", "Etiket kâğıdı ve baskı", "Kâğıt türünü (3×7, 3×8, 2×7) seçip baskı önizlemesini açın.")),
    ]},
    "istatistik": {"baslik": "İstatistik", "ozet": "Son yılların çalışan, kadın çalışan ve ihracat toplamları.", "ogeler": [
        O(("h2", "Toplam çalışan", "Grafikler", "Yıllara göre toplamlar; üzerine gelince değer görünür.")),
        O(("h2", "Veri kapsamı", "Veri kapsamı", "Her yıl kaç firmanın veri girdiği; eksik veri yorumlanırken dikkate alınmalı.")),
    ]},
    "egitimler": {"baslik": "Eğitim ve toplantılar", "ozet": "Düzenlenen eğitim ve toplantıların kaydı.", "ogeler": [
        O(("a.btn", "Yeni", "Yeni kayıt", "Yeni eğitim / toplantı kaydı ekler.")),
        O((".filters", "", "Arama", "Konu ya da tarihe göre arayın.")),
    ]},
    "veri_kontrol": {"baslik": "Veri kontrol", "ozet": "Access'ten aktarımda birleştirilen ve eksik kalan kayıtlar.", "ogeler": [
        O(("h2", "Birleştirilen", "Birleştirilen firmalar", "Access'te tekrar eden ve tek kayıtta birleştirilen firmalar.")),
    ]},

    # ---------------- Personel izinleri ----------------
    "izinlerim": {"baslik": "İzinler", "ozet": "Kendi izin durumunuz; birim amiriyseniz ekibinizin, yöneticiyseniz tüm personelin izinleri.", "ogeler": [
        O((".kisi-secici .kisi.ben", "", "Ben", "Kendi izin bakiyeniz ve geçmişiniz.")),
        O((".kisi-secici .kisi", "özeti", "Ekip / personel özeti", "Herkesin hak, kullanılan, kalan ve sonraki hak ediş bilgisini tablo hâlinde gösterir.")),
        O((".kisi-secici .satir .grup", "", "Kişi seçici", "Birimlere göre gruplu kişiler. Bir kişiye tıklayınca ekran o kişiye geçer. Turuncu sayı onay bekleyen gün sayısıdır.")),
        O((".balance", "", "Bakiye kutuları", "Kalan yıllık izin, toplam hak, kullanılan ve bir sonraki hak ediş tarihi.")),
        O(("h2", "İzin geçmişi", "İzin geçmişi", "Tüm izinler ve durumları. Yalnız yeşil 'Onaylandı' süreci bitmiş izindir; turuncu olanlar beklemededir. 📎 imzalı evrak yüklü demektir.")),
        O(("form[action='/izin/talep']", "", "İzin talebi", "Tür ve tarihleri seçin; iş günü resmi tatiller düşülerek hesaplanır. Birim amiri ekibi adına açtığında birim onayı verilmiş sayılır.")),
    ]},
    "izin_detay": {"baslik": "İzin kaydı", "ozet": "Bir izin talebinin bilgileri, onay aşamaları, kararlar ve imzalı evrak.", "ogeler": [
        O(("a.btn", "Dilekçe", "Dilekçe yazdır", "Talep edenin kuruma yazdığı dilekçeyi yazdırır.")),
        O(("a.btn", "formu yazdır", "Form yazdır", "FR.27 (yıllık) ya da FR.28 (mazeret) formunu doldurulmuş olarak yazdırır.")),
        O((".steps", "", "Onay aşamaları", "Talep → Birim amiri → Bölge Müdürü (müdür izninde Yönetim Kurulu) → Sekreterya. Turuncu: şu an beklenen aşama; kırmızı: ret.")),
        O((".alert-box", "Birim amiri", "Birim amiri kararı", "Birim amiri 'Uygundur' ya da 'Uygun değildir' der; ret gerekçesi yazılabilir.")),
        O((".alert-box", "Bölge Müdürü kararı", "Bölge Müdürü kararı", "Onaylanınca izin imzalı evrak için sekreteryaya düşer.")),
        O((".alert-box", "Sekreterya", "Sekreterya", "Dilekçe ve formu yazdırıp ıslak imzalatın, taranmış evrakı yükleyin, sonra onayı tamamlayın. Evrak yüklenmeden tamamlanamaz.")),
        O(("#belgeler", "", "Belgeler", "İzne bağlı taranmış imzalı evraklar; tıklayınca açılır. Evrakı yalnız Bölge Müdürü silebilir; evrak yüklü izin, evrak silinmeden iptal edilemez.")),
        O(("h2", "İşlem geçmişi", "İşlem geçmişi", "Kim, ne zaman, hangi işlemi yaptı.")),
    ]},
    "izin_onay": {"baslik": "İzin onayları", "ozet": "Sizin işlem yapmanız gereken izin talepleri. Sol menüdeki turuncu sayı buradaki bekleyenlerin toplamıdır.", "ogeler": [
        O(("h2", "Birim amiri onayınızı", "Birim amiri kuyruğu", "Ekibinizden gelen, onayınızı bekleyen talepler.")),
        O(("h2", "Bölge Müdürü onayınızı", "Bölge Müdürü kuyruğu", "Birim amirinin uygun gördüğü ya da doğrudan gelen talepler.")),
        O(("h2", "Sekreterya", "Sekreterya kuyruğu", "Müdürün onayladığı izinler: yazdır, imzalat, tarayıp yükle, onayı tamamla.")),
        O(("h2", "Yönetim Kurulu", "Yönetim Kurulu", "Bölge Müdürünün kendi izin talepleri; YK kararı ve imzalı evrakla tamamlanır.")),
        O(("a.btn", "", "İncele / karar ver", "Talebin ayrıntısını açar; karar orada verilir. Talep, onay ya da ret verilene kadar bu listede kalır.")),
    ]},
    "izin_evrak": {"baslik": "İmzalı izin evrakı", "ozet": "Sekreteryanın taranmış imzalı izin evraklarını ilgili izne yüklediği ekran.", "ogeler": [
        O((".kisi-secici", "", "Personel seçimi", "Kişiye tıklayın. Turuncu sayı, evrakı henüz yüklenmemiş onaylı izin adedidir.")),
        O(("table.evrak", "", "İzin listesi", "Kişinin tüm izinleri; evrakı eksik olanlar açık sarı satırdadır, eksik olan evrak (form / dilekçe) turuncu yazılır.")),
        O(("table.evrak a.btn", "Dilekçe", "Yazdır", "Dilekçeyi ve FR.27 / FR.28 formunu doldurulmuş olarak yazdırır; ıslak imza için kullanılır.")),
        O((".evrak-form", "", "Evrak yükle", "Evrak türünü (imzalı form, dilekçe, YK kararı…) seçin, dosyayı seçip 'Yükle'ye basın; evrak o izne bağlanır. 'Onayı tamamla' işaretliyse izin onaylanır.")),
        O(("details summary", "Listede olmayan", "Listede olmayan izin", "Kâğıtta olup sistemde olmayan eski bir izni önce ekleyin, sonra evrakını yükleyin.")),
    ]},
    "izin_formlari": {"baslik": "İzin formları", "ozet": "Dilekçe, FR.27 ve FR.28'in ekranda düzenlendiği yer. Kaydedilen düzen sonraki tüm formlarda kullanılır.", "ogeler": [
        O((".segment", "", "Form seçimi", "Düzenlenecek formu seçin.")),
        O((".arac-cubugu", "", "Araç çubuğu", "Kalın, italik, hizalama, yazı boyutu; '+ Alan ekle' ile sistemin dolduracağı bir alanı imlecin yerine ekler.")),
        O(("#editor", "", "Form", "Metne tıklayıp düzenleyin. Sarı kutucuklar doldurulacak alanlardır (ad, tarih, izin bilgisi tablosu, imza blokları…).")),
        O(("#kaydet-form", "", "Kaydet", "Formu kaydeder; bundan sonra çıkan tüm formlar bu düzende olur.")),
        O(("button", "Özgün forma dön", "Özgün forma dön", "Sistemle gelen ilk hâle döner; mevcut hâl geçmişte kalır.")),
        O(("a.btn", "önizle", "Önizle", "Formu son izin kaydıyla doldurulmuş olarak gösterir.")),
    ]},
    "personel_liste": {"baslik": "Personel ve bakiyeler", "ozet": "Tüm personel, izin bakiyeleri ve birim yapısı.", "ogeler": [
        O((".segment", "", "Çalışanlar / Ayrılanlar / Tümü", "Listede kimlerin görüneceğini seçer.")),
        O(("a.btn", "Excel", "Excel", "Bakiyeleri Excel olarak indirir.")),
        O(("a.btn", "Yeni personel", "Yeni personel", "Yeni personel kaydı açar.")),
        O((".t", "", "Personel listesi", "Kıdem, hak, kullanılan ve kalan izin; bağlı olduğu amir ve talebi kimin açtığı. Ada tıklayınca personel kartı açılır.")),
        O(("a", "Şablonu indirin", "Birim yapısı şablonu", "Güncel personelle dolu Excel'i indirir; birim, amir, rol ve talebi kimin açacağı açılır listeden seçilir.")),
        O(("form[action='/personel/birim-excel']", "", "Excel yükle", "Doldurduğunuz şablonu yükler; birim yapısı topluca güncellenir.")),
    ]},
    "personel_detay": {"baslik": "Personel kartı", "ozet": "Bir personelin izin bakiyesi, bilgileri, bağlılıkları ve izin arşivi.", "ogeler": [
        O(("a.btn", "Düzenle", "Düzenle", "Görev, birim, bağlı amir ve 'izin talebini kim açar' ayarı.")),
        O((".balance", "", "Bakiye", "Kalan, hak edilen, kullanılan ve sonraki hak ediş.")),
        O(("h2", "İzin arşivi", "İzin arşivi", "Kişinin tüm izinleri; soluk olanlar işe giriş öncesi, iptal ya da ret.")),
        O(("h2", "Bilgiler", "Bilgiler", "Bağlı olduğu amir, talebi kimin açtığı ve (amirse) bağlı personeli.")),
        O(("h2", "yıllara dağılımı", "Kalan hakkın yılları", "Kullanılmamış iznin hangi hizmet yılından kaldığı.")),
        O(("h2", "Geçmiş", "Geçmiş izin işle", "Kâğıtta onaylanmış eski bir izni doğrudan onaylı olarak ekler.")),
    ]},
    "personel_duzenle": {"baslik": "Personel düzenleme", "ozet": "Personel bilgileri ve izin akışındaki yeri.", "ogeler": [
        O(("select[name=birim]", "", "Birim", "Birimler listesinden seçilir; yeni birim Birimler sayfasından eklenir.")),
        O(("select[name=kademe]", "", "Kademe", "Personel, birim amiri ya da Bölge Müdürü. Bölge Müdürünün izni Yönetim Kuruluna gider.")),
        O(("select[name=birim_sorumlusu_id]", "", "Bağlı olduğu birim amiri", "İzin talebini ilk onaylayan / açan kişi.")),
        O(("input[name=talep_acan]", "", "İzin talebini kim açar?", "Birim amiri açar (saha personeli) ya da kendisi açar (amirinin onayına gider).")),
        O(("input[name=ise_giris]", "", "İşe giriş ve doğum tarihi", "Hak ediş bunlara göre hesaplanır (50 yaş kuralı için doğum tarihi gerekir).")),
        O((".savebar", "", "Kaydet", "Değişiklikleri kaydeder.")),
    ]},
    "birimler": {"baslik": "Birimler", "ozet": "Personel kartında ve Excel şablonunda seçilebilen birimler.", "ogeler": [
        O((".birim-satir", "", "Birim satırı", "Adı ya da sırayı değiştirip 'Kaydet'e basın; ad değişikliği o birimdeki personele de yansır. 'aktif' kaldırılırsa seçimlerde görünmez.")),
        O(("form[action='/birimler/kaydet'] input[name=ad][placeholder]", "", "Yeni birim", "Yeni birim ekler.")),
        O(("a.btn", "şablonunu indir", "Excel şablonu", "Birim yapısı Excel şablonunu indirir.")),
    ]},
    "tatiller": {"baslik": "Resmi tatiller", "ozet": "İzin gün hesabında düşülen günler.", "ogeler": [
        O((".t", "", "Tatil listesi", "Kayıtlı tatiller; yarım günler (arife) 0,5 sayılır.")),
        O(("form[action='/tatiller/ekle']", "", "Tatil ekle", "Dini bayramlar her yıl değiştiği için yeni yılın tarihlerini buradan ekleyin.")),
    ]},

    # ---------------- Sözleşmeler ----------------
    "sozlesmeler": {"baslik": "Sözleşme takibi", "ozet": "Tüm sözleşmeler, bitiş ve ödeme uyarıları.", "ogeler": [
        O((".alert-box", "", "Uyarılar", "Bitişi yaklaşan / biten sözleşmeler, geciken ve yaklaşan ödemeler, oranı girilmesi gereken artışlar.")),
        O((".filters", "", "Süzgeçler", "Ara; türe ve duruma (aktif, bitişi yaklaşan, gecikmiş ödemesi olan…) göre süz.")),
        O(("a.btn", "Excel", "Excel", "Listeyi Excel olarak indirir.")),
        O(("a.btn", "Yeni sözleşme", "Yeni sözleşme", "Yeni sözleşme kaydı açar.")),
        O((".t", "", "Liste", "Bedel kalemleri, ödenen / kalan ve sonraki vade. Ada tıklayınca sözleşme açılır.")),
    ]},
    "sozlesme_detay": {"baslik": "Sözleşme", "ozet": "Sözleşmenin bedel kalemleri, artışları, ödemeleri ve belgeleri.", "ogeler": [
        O((".grid.g4", "", "Özet", "Toplam bedel; para birimine göre ödenen, kalan ve vadesi geçmiş tutarlar.")),
        O(("#kalemler", "", "Bedel kalemleri", "Ana bedel, bakım, servis… her kalemin güncel tutarı ve artış kuralı.")),
        O(("#kalemler details", "", "Artış girişi", "TÜFE/ÜFE oranı, döviz kuru ya da elle oran girilir; ödenmemiş taksitler yeniden hesaplanır.")),
        O(("#odemeler .segment, #odemeler .actions", "", "Yıl seçimi", "Ödemeleri yıla göre süzer.")),
        O(("details.islem summary", "", "Kapat / İşlemler", "Ödemeyi fatura no, tarih, tutar ve dekontla kapatır; kapatılmışı gerekçe yazarak yeniden açar. Her işlem geçmişte saklanır.")),
        O(("#odemeler details summary.btn", "Ödeme satırı ekle", "Ödeme satırı ekle", "Plan dışı ya da geçmişte yapılmış ödemeyi ekler.")),
        O(("#belgeler", "", "Belgeler", "Taranmış sözleşme ve ekleri; tıklayınca tarayıcıda açılır.")),
    ]},
    "sozlesme_duzenle": {"baslik": "Sözleşme girişi", "ozet": "Sözleşme bilgileri, bedel kalemleri ve taranmış belgeler.", "ogeler": [
        O(("h2", "Taraf", "Taraf ve hizmet", "Kurum / firma, hizmet türü ve sözleşme no.")),
        O(("h2", "Süre", "Süre ve toplam bedel", "Başlangıç, bitiş, hatırlatma süresi ve para birimi.")),
        O(("#kalemler-kart", "", "Bedel kalemleri", "Her kalem için tutar, para birimi, ödeme periyodu ve artış türü (oran, tutar, TÜFE/ÜFE, döviz, elle).")),
        O(("button", "Kalem ekle", "Kalem ekle", "Yeni bir bedel kalemi ekler.")),
        O(("input[name=dosyalar]", "", "Taranmış sözleşme", "PDF ya da fotoğrafları yükleyin; birden çok dosya seçilebilir.")),
        O((".savebar", "", "Kaydet", "Kaydeder ve ödeme planını oluşturur.")),
    ]},

    # ---------------- Yönetim ----------------
    "kullanicilar": {"baslik": "Kullanıcılar", "ozet": "Portala giriş yapan hesaplar ve rolleri.", "ogeler": [
        O(("a.btn", "Yeni kullanıcı", "Yeni kullanıcı", "Personel listesinden seçerek hesap açar.")),
        O((".t", "", "Hesaplar", "Portal rolü, izin rolü (sekreterya / Bölge Müdürü), sözleşme yetkisi ve bağlı personel.")),
        O(("h2", "Hesabı olmayan", "Hesabı olmayan personel", "Kişi bazında 'Hesap aç'. Talebi amiri tarafından açılan saha personeline hesap gerekmez.")),
        O(("h2", "Roller", "Roller", "Rollerin kısa açıklaması.")),
    ]},
    "kullanici_duzenle": {"baslik": "Kullanıcı hesabı", "ozet": "Hesap bilgileri ve yetkiler.", "ogeler": [
        O(("#personel", "", "Personel", "Hesabın bağlı olduğu personel; seçince görev, amir ve bağlı personel bilgisi gelir.")),
        O(("#parola", "", "Parola", "Geçici parola; 'Üret' güçlü parola oluşturur. Kullanıcı ilk girişte kendi parolasını belirler.")),
        O(("select[name=izin_rol]", "", "İzin rolü", "Sekreterya (evrak kayıt) ya da Bölge Müdürü. Birim amirliği personel kartından gelir.")),
        O((".savebar", "", "Kaydet", "Hesabı kaydeder.")),
    ]},
    "ayarlar": {"baslik": "Ayarlar", "ozet": "Kurum bilgileri ve hatırlatma e-postası.", "ogeler": [
        O(("h2", "Kurum", "Kurum", "Kurum adı, müdür unvanı ve adı.")),
        O(("h2", "hatırlatma", "Sözleşme hatırlatmaları", "Günlük hatırlatma e-postasını alacak adresler.")),
    ]},
    "parola": {"baslik": "Parola değiştir", "ozet": "Kendi parolanızı değiştirin.", "ogeler": [
        O(("input[name=yeni]", "", "Yeni parola", "En az 10 karakter.")),
        O(("input[type=checkbox]", "", "Parolaları göster", "Yazdığınızı görmek için işaretleyin.")),
    ]},
}


def ogeler(anahtar: str) -> list[dict]:
    y = YARDIM.get(anahtar) or {}
    return [{"no": n, "sec": s, "metin": m, "baslik": b, "aciklama": a} for n, (s, m, b, a) in enumerate(y.get("ogeler", []), 1)]


def json_veri(anahtar: str) -> str:
    """Sayfaya gömülecek rehber verisi (<script type=application/json> içinde güvenli)."""
    import json
    y = YARDIM[anahtar]
    v = {"baslik": y["baslik"], "ozet": y["ozet"], "ogeler": ogeler(anahtar)}
    return json.dumps(v, ensure_ascii=False).replace("</", "<\\/")
