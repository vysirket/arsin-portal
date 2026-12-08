-- Arsin OSB Yatırımcı Portalı — veritabanı şeması (v1)

CREATE TABLE IF NOT EXISTS kullanici (
    id            serial PRIMARY KEY,
    kullanici_adi text NOT NULL UNIQUE,
    ad_soyad      text NOT NULL,
    parola_hash   text NOT NULL,
    rol           text NOT NULL DEFAULT 'personel' CHECK (rol IN ('yonetici','personel','salt_okuma')),
    aktif         boolean NOT NULL DEFAULT true,
    olusturma     timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS sektor (
    id      serial PRIMARY KEY,
    nace    text,              -- NACE bölüm kodu (ör. 10)
    ad      text NOT NULL UNIQUE
);

CREATE TABLE IF NOT EXISTS firma (
    id                  serial PRIMARY KEY,
    eski_sira_no        integer,               -- Access'teki "Firma Sira No"
    kisa_ad             text,
    unvan               text NOT NULL,
    durum               text NOT NULL DEFAULT 'belirsiz'
                        CHECK (durum IN ('proje','insaat','uretimde','durdu','belirsiz')),
    sektor_id           integer REFERENCES sektor(id),
    uretim_konusu       text,
    -- iletişim
    adres1 text, adres2 text, sehir text, posta_kodu text, ulke text,
    telefon1 text, telefon2 text, fax text, eposta text, web text,
    -- vergi / kuruluş
    vergi_dairesi text, vergi_no text, kurulus text,
    -- istihdam
    calisan_sayisi integer, kadin_calisan integer, universite_mezunu integer, engelli_calisan integer,
    -- kalite / kapasite / dış ticaret
    kalite_belgesi_var boolean NOT NULL DEFAULT false,
    kalite_belgeleri text, uretim_kapasitesi text, kapasite_kullanim text,
    ihracat_ulkeler text, ihracat_tutari_usd numeric(16,2), ihrac_mallar text,
    ithalat_ulkeler text, ithalat_tutari text, ithal_mallar text, makine_ithalat_ulkeler text,
    -- abonelikler
    elektrik_abone_no text, su_abone_no text, dogalgaz_abone_no text,
    -- izin / ruhsat / çevre
    isyeri_ruhsati boolean NOT NULL DEFAULT false,
    yapi_ruhsati boolean NOT NULL DEFAULT false,
    yapi_kullanma_izni boolean NOT NULL DEFAULT false,
    baglanti_izni boolean NOT NULL DEFAULT false,
    yapi_kayit_belgesi boolean NOT NULL DEFAULT false,
    imara_aykiri boolean NOT NULL DEFAULT false,
    on_aritma_gerekli boolean NOT NULL DEFAULT false,
    kaldirim_isgali boolean NOT NULL DEFAULT false,
    kuyu_suyu boolean NOT NULL DEFAULT false,
    yesil_alan_kiralik boolean NOT NULL DEFAULT false,
    cevre_danismani text,
    geri_donusum_firmasi text,
    -- borç (firma geneli; Access'teki serbest alanlar)
    guncel_borc numeric(14,2),
    -- notlar
    talep_gorusme_notu text,
    not_ text,
    son_gorusme date,
    son_guncelleme date,
    -- yatırımcı portalı (v3) — parola düz metin olarak TAŞINMAZ
    portal_kullanici text,
    portal_parola_hash text,
    -- izlenebilirlik
    birlesen_kayitlar text,  -- Access'te ayrı satır olup birleştirilen kayıtlar
    olusturma timestamptz NOT NULL DEFAULT now(),
    guncelleme timestamptz NOT NULL DEFAULT now(),
    guncelleyen text
);
CREATE INDEX IF NOT EXISTS firma_unvan_idx ON firma (lower(unvan));

CREATE TABLE IF NOT EXISTS yetkili (
    id        serial PRIMARY KEY,
    firma_id  integer NOT NULL REFERENCES firma(id) ON DELETE CASCADE,
    ad_soyad  text NOT NULL,
    gorev     text,
    telefon   text,
    eposta    text,
    sira      integer NOT NULL DEFAULT 1
);

CREATE TABLE IF NOT EXISTS parsel (
    id              serial PRIMARY KEY,
    firma_id        integer NOT NULL REFERENCES firma(id) ON DELETE CASCADE,
    ada             text,
    parsel          text,
    pafta           text,
    adres_kodu      text,
    alan_m2         numeric(12,2),
    kapali_alan_m2  numeric(12,2),
    kullanim        text NOT NULL DEFAULT 'malik' CHECK (kullanim IN ('malik','kiraci')),
    kiralayan       text,
    tapu_alindi     boolean NOT NULL DEFAULT false,
    m2_birim_fiyat  numeric(10,2),
    yillik_borc     numeric(14,2),
    aylik_borc      numeric(14,2)
);
CREATE INDEX IF NOT EXISTS parsel_firma_idx ON parsel (firma_id);

-- OSB'ler, odalar, devlet kurumları, bağlantılı firmalar: tek tablo
CREATE TABLE IF NOT EXISTS kurum (
    id serial PRIMARY KEY,
    tur text NOT NULL,      -- 'OSB', 'Teşvikli OSB', 'Sanayi ve Ticaret Odası', 'Devlet Kurumu', 'Bağlantılı Firma'
    ad text NOT NULL, yetkili text, telefon1 text, telefon2 text, fax text,
    eposta text, web text, adres text, sehir text, posta_kodu text, aciklama text
);

-- Protokol, basın, yönetim kurulu, huzur hakları: tek kişi tablosu + gruplar
CREATE TABLE IF NOT EXISTS kisi (
    id serial PRIMARY KEY,
    ad_soyad text NOT NULL, unvan text, kurum text, adres text, sehir text,
    gruplar text[] NOT NULL DEFAULT '{}'
);

CREATE TABLE IF NOT EXISTS rehber (
    id serial PRIMARY KEY,
    firma_adi text, kisi_adi text, telefon1 text, telefon2 text, telefon3 text,
    fax1 text, fax2 text, eposta text, web text, not_ text
);

CREATE TABLE IF NOT EXISTS egitim (
    id serial PRIMARY KEY,
    kayit_tarihi date, baslangic date, bitis date,
    firma_adi text, konu text, katilimci_sayisi integer,
    egiticiler text, telefonlar text, eposta text, aciklama text
);

CREATE TABLE IF NOT EXISTS degisiklik_kaydi (
    id serial PRIMARY KEY,
    zaman timestamptz NOT NULL DEFAULT now(),
    kullanici text NOT NULL,
    tablo text NOT NULL,
    kayit_id integer NOT NULL,
    alan text NOT NULL,
    eski text, yeni text
);

-- v2 (müşteri gereksinimleri, Kasım 2026)
ALTER TABLE firma ADD COLUMN IF NOT EXISTS nace_kodu text;
ALTER TABLE firma ADD COLUMN IF NOT EXISTS ticaret_sicil_no text;
ALTER TABLE firma ADD COLUMN IF NOT EXISTS cevre_danismani_var boolean NOT NULL DEFAULT false;
ALTER TABLE firma ADD COLUMN IF NOT EXISTS geri_donusum_var boolean NOT NULL DEFAULT false;
ALTER TABLE firma ADD COLUMN IF NOT EXISTS ithalat_tutari_usd numeric(16,2);

-- Yıllara göre firma verileri (geçmişe dönük raporlama ve grafikler)
CREATE TABLE IF NOT EXISTS firma_yillik (
    firma_id            integer NOT NULL REFERENCES firma(id) ON DELETE CASCADE,
    yil                 integer NOT NULL CHECK (yil BETWEEN 1990 AND 2100),
    calisan_sayisi      integer,
    kadin_calisan       integer,
    universite_mezunu   integer,
    engelli_calisan     integer,
    ihracat_tutari_usd  numeric(16,2),
    ithalat_tutari_usd  numeric(16,2),
    kapasite_kullanim   text,
    kaynak              text,          -- 'Access aktarımı', 'Firma kartı', 'Excel yükleme'
    guncelleme          timestamptz NOT NULL DEFAULT now(),
    guncelleyen         text,
    PRIMARY KEY (firma_id, yil)
);

-- ============================================================
-- v3: İdari İşler — personel izinleri ve sözleşme takibi (Aralık 2026)
-- ============================================================
ALTER TABLE kullanici DROP CONSTRAINT IF EXISTS kullanici_rol_check;
ALTER TABLE kullanici ADD CONSTRAINT kullanici_rol_check CHECK (rol IN ('yonetici','personel','salt_okuma','calisan'));
ALTER TABLE kullanici ADD COLUMN IF NOT EXISTS eposta text;
ALTER TABLE kullanici ADD COLUMN IF NOT EXISTS izin_rol text CHECK (izin_rol IN ('asistan','mudur'));
ALTER TABLE kullanici ADD COLUMN IF NOT EXISTS sozlesme_yetki boolean NOT NULL DEFAULT false;
ALTER TABLE kullanici ADD COLUMN IF NOT EXISTS parola_degistir boolean NOT NULL DEFAULT false;

CREATE TABLE IF NOT EXISTS personel (
    id                  serial PRIMARY KEY,
    ad_soyad            text NOT NULL,
    tc_no               text,
    gorev               text,
    birim               text,
    ise_giris           date NOT NULL,
    dogum_tarihi        date,
    birim_sorumlusu_id  integer REFERENCES personel(id) ON DELETE SET NULL,
    telefon             text,
    eposta              text,
    adres               text,
    izin_duzeltme       numeric(6,1) NOT NULL DEFAULT 0,   -- elle devir/düzeltme (+/- gün)
    aktif               boolean NOT NULL DEFAULT true,
    ayrilis_tarihi      date,
    notlar              text,
    olusturma           timestamptz NOT NULL DEFAULT now()
);
ALTER TABLE kullanici ADD COLUMN IF NOT EXISTS personel_id integer REFERENCES personel(id) ON DELETE SET NULL;

CREATE TABLE IF NOT EXISTS tatil (
    tarih   date PRIMARY KEY,
    ad      text NOT NULL,
    yarim   boolean NOT NULL DEFAULT false     -- arife: öğleden sonra tatil
);

CREATE TABLE IF NOT EXISTS izin (
    id               serial PRIMARY KEY,
    personel_id      integer NOT NULL REFERENCES personel(id) ON DELETE CASCADE,
    tur              text NOT NULL DEFAULT 'yillik' CHECK (tur IN ('yillik','mazeret','ucretsiz','raporlu','diger')),
    baslangic        date NOT NULL,
    bitis            date,
    gun              numeric(5,1) NOT NULL DEFAULT 0,
    cikis_saati      text,
    donus_saati      text,
    neden            text,                    -- mazeret nedeni / açıklama
    izin_adresi      text,
    izin_telefonu    text,
    durum            text NOT NULL DEFAULT 'birim' CHECK (durum IN ('birim','asistan','mudur','onaylandi','reddedildi','iptal')),
    kaynak           text NOT NULL DEFAULT 'sistem',  -- 'sistem' | 'Excel aktarımı' | 'elle giriş'
    talep_eden       text,
    talep_zamani     timestamptz NOT NULL DEFAULT now(),
    birim_onaylayan  text,
    birim_zamani     timestamptz,
    hazirlayan       text,
    hazirlama_zamani timestamptz,
    mudur_onaylayan  text,
    mudur_zamani     timestamptz,
    red_nedeni       text,
    evrak_sayi       text
);
CREATE INDEX IF NOT EXISTS izin_personel_idx ON izin (personel_id, baslangic);

CREATE TABLE IF NOT EXISTS izin_hareket (
    id        serial PRIMARY KEY,
    izin_id   integer NOT NULL REFERENCES izin(id) ON DELETE CASCADE,
    zaman     timestamptz NOT NULL DEFAULT now(),
    kullanici text NOT NULL,
    islem     text NOT NULL,
    not_      text
);

CREATE TABLE IF NOT EXISTS sozlesme (
    id                serial PRIMARY KEY,
    taraf_turu        text NOT NULL DEFAULT 'tedarikci' CHECK (taraf_turu IN ('firma','tedarikci','kurum')),
    firma_id          integer REFERENCES firma(id) ON DELETE SET NULL,
    karsi_taraf       text NOT NULL,
    hizmet_turu       text,
    konu              text,
    sozlesme_no       text,
    baslangic         date,
    bitis             date,
    otomatik_yenileme boolean NOT NULL DEFAULT false,
    bedel             numeric(16,2),
    para_birimi       text NOT NULL DEFAULT 'TL',
    kdv_dahil         boolean NOT NULL DEFAULT false,
    odeme_yonu        text NOT NULL DEFAULT 'odeme' CHECK (odeme_yonu IN ('odeme','tahsilat')),
    odeme_periyodu    text NOT NULL DEFAULT 'aylik' CHECK (odeme_periyodu IN ('tek','aylik','3aylik','6aylik','yillik','diger')),
    odeme_tutari      numeric(16,2),
    odeme_gunu        integer CHECK (odeme_gunu BETWEEN 1 AND 31),
    teminat_tutari    numeric(16,2),
    teminat_iade      boolean NOT NULL DEFAULT false,
    sorumlu           text,
    hatirlatma_gun    integer NOT NULL DEFAULT 30,
    durum             text NOT NULL DEFAULT 'aktif' CHECK (durum IN ('aktif','feshedildi','tamamlandi')),
    notlar            text,
    olusturma         timestamptz NOT NULL DEFAULT now(),
    guncelleyen       text
);

CREATE TABLE IF NOT EXISTS sozlesme_odeme (
    id            serial PRIMARY KEY,
    sozlesme_id   integer NOT NULL REFERENCES sozlesme(id) ON DELETE CASCADE,
    vade          date NOT NULL,
    tutar         numeric(16,2),
    odendi        boolean NOT NULL DEFAULT false,
    odeme_tarihi  date,
    aciklama      text
);
CREATE INDEX IF NOT EXISTS sozlesme_odeme_vade_idx ON sozlesme_odeme (vade) WHERE NOT odendi;

CREATE TABLE IF NOT EXISTS belge (
    id          serial PRIMARY KEY,
    tablo       text NOT NULL CHECK (tablo IN ('izin','sozlesme')),
    kayit_id    integer NOT NULL,
    dosya_adi   text NOT NULL,
    yol         text NOT NULL,
    boyut       integer,
    aciklama    text,
    yukleyen    text,
    yukleme     timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS belge_kayit_idx ON belge (tablo, kayit_id);

CREATE TABLE IF NOT EXISTS ayar (
    anahtar text PRIMARY KEY,
    deger   text
);

INSERT INTO tatil (tarih, ad, yarim) VALUES
 ('2025-01-01','Yılbaşı',false),('2025-03-29','Ramazan Bayramı arifesi',true),('2025-03-30','Ramazan Bayramı',false),('2025-03-31','Ramazan Bayramı',false),('2025-04-01','Ramazan Bayramı',false),
 ('2025-04-23','Ulusal Egemenlik ve Çocuk Bayramı',false),('2025-05-01','Emek ve Dayanışma Günü',false),('2025-05-19','Atatürk''ü Anma, Gençlik ve Spor Bayramı',false),
 ('2025-06-05','Kurban Bayramı arifesi',true),('2025-06-06','Kurban Bayramı',false),('2025-06-07','Kurban Bayramı',false),('2025-06-08','Kurban Bayramı',false),('2025-06-09','Kurban Bayramı',false),
 ('2025-07-15','Demokrasi ve Milli Birlik Günü',false),('2025-08-30','Zafer Bayramı',false),('2025-10-28','Cumhuriyet Bayramı arifesi',true),('2025-10-29','Cumhuriyet Bayramı',false),
 ('2026-01-01','Yılbaşı',false),('2026-03-19','Ramazan Bayramı arifesi',true),('2026-03-20','Ramazan Bayramı',false),('2026-03-21','Ramazan Bayramı',false),('2026-03-22','Ramazan Bayramı',false),
 ('2026-04-23','Ulusal Egemenlik ve Çocuk Bayramı',false),('2026-05-01','Emek ve Dayanışma Günü',false),('2026-05-19','Atatürk''ü Anma, Gençlik ve Spor Bayramı',false),
 ('2026-05-26','Kurban Bayramı arifesi',true),('2026-05-27','Kurban Bayramı',false),('2026-05-28','Kurban Bayramı',false),('2026-05-29','Kurban Bayramı',false),('2026-05-30','Kurban Bayramı',false),
 ('2026-07-15','Demokrasi ve Milli Birlik Günü',false),('2026-08-30','Zafer Bayramı',false),('2026-10-28','Cumhuriyet Bayramı arifesi',true),('2026-10-29','Cumhuriyet Bayramı',false),
 ('2027-01-01','Yılbaşı',false),('2027-03-08','Ramazan Bayramı arifesi',true),('2027-03-09','Ramazan Bayramı',false),('2027-03-10','Ramazan Bayramı',false),('2027-03-11','Ramazan Bayramı',false),
 ('2027-04-23','Ulusal Egemenlik ve Çocuk Bayramı',false),('2027-05-01','Emek ve Dayanışma Günü',false),('2027-05-15','Kurban Bayramı arifesi',true),('2027-05-16','Kurban Bayramı',false),
 ('2027-05-17','Kurban Bayramı',false),('2027-05-18','Kurban Bayramı',false),('2027-05-19','Kurban Bayramı / Atatürk''ü Anma, Gençlik ve Spor Bayramı',false),
 ('2027-07-15','Demokrasi ve Milli Birlik Günü',false),('2027-08-30','Zafer Bayramı',false),('2027-10-28','Cumhuriyet Bayramı arifesi',true),('2027-10-29','Cumhuriyet Bayramı',false)
ON CONFLICT (tarih) DO NOTHING;

INSERT INTO ayar (anahtar, deger) VALUES
 ('kurum_adi', 'TRABZON ARSİN ORGANİZE SANAYİ BÖLGESİ'),
 ('mudur_unvan', 'Bölge Müdürü'),
 ('mudur_adi', ''),
 ('hatirlatma_eposta', ''),
 ('on_yazi', 'Bölge Müdürlüğümüzde {gorev} olarak görev yapan {ad_soyad}, {bas} – {bit} tarihleri arasında {gun} iş günü yıllık ücretli izin kullanmak istemektedir.

Personelin {bugun} tarihi itibarıyla {kalan_once} gün yıllık izin hakkı bulunmakta olup talep edilen izin kullanıldığında {kalan_sonra} gün izin hakkı kalacaktır. Birim sorumlusu talebi uygun görmüştür.

İlgili yıllık izin talep formu ekte sunulmuştur. Bilgilerinize ve gereğini arz ederim.')
ON CONFLICT (anahtar) DO NOTHING;
